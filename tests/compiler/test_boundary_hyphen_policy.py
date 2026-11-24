"""Test-first contract for shared boundary hyphen policy (prose page breaks, margin seams, footnotes)."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from akshara.compiler.book_ast import build_book_ast
from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.extraction.hyphen_policy import decide_boundary_hyphen_action, join_boundary_tagged_pair
from akshara.extraction.pipeline import _deterministic_boundary_decision


def _setup_repo(tmp_path: Path) -> tuple[RepoPaths, BookConfig]:
    repo = RepoPaths.from_root(tmp_path)
    col_dir = repo.root / "collections"
    col_dir.mkdir(parents=True, exist_ok=True)
    (col_dir / "sample.toml").write_text('slug = "sample"\ntitle = "Sample"\n', encoding="utf-8")
    cfg = BookConfig(
        book_id="mini-hyphen",
        collection="sample",
        title="Hyphen Policy Test",
        authors=["Tester"],
        language="en",
        declared_scripts=["latin"],
    )
    cfg.save(paths=repo)
    return repo, cfg


def _two_page_env(p1_blocks: list[dict], p2_blocks: list[dict]) -> dict:
    return {
        "version": "block-ir-v2",
        "book_id": "mini-hyphen",
        "run_id": "canon-v1",
        "source_pdf_sha256": "a" * 64,
        "page_count": 2,
        "pages": [
            {
                "page_number": 1,
                "status": "extracted",
                "printed_folio": "1",
                "page_orientation": "upright",
                "source_page_sha256": "1" * 64,
                "warning_codes": [],
                "provenance": {"provider": "gemini", "model": "gemini-3.8-flash"},
            },
            {
                "page_number": 2,
                "status": "extracted",
                "printed_folio": "2",
                "page_orientation": "upright",
                "source_page_sha256": "2" * 64,
                "warning_codes": [],
                "provenance": {"provider": "gemini", "model": "gemini-3.8-flash"},
            },
        ],
        "blocks": [*p1_blocks, *p2_blocks],
    }


def _blk(
    bid: str,
    pnum: int,
    ro: int,
    btype: str,
    tagged: str,
    *,
    bbox: list[int] | None = None,
    note_label: str | None = None,
    cont_prev: bool = False,
    cont_next: bool = False,
) -> dict:
    return {
        "block_id": bid,
        "page_number": pnum,
        "reading_order": ro,
        "type": btype,
        "bbox": bbox or [100, 120 + ro * 40, 880, 150 + ro * 40],
        "tagged_text": tagged,
        "plain_text": tagged.replace("<i>", "").replace("</i>", ""),
        "style_spans": [],
        **({"note_label": note_label} if note_label is not None else {}),
        **({"continues_from_prev": True} if cont_prev else {}),
        **({"continues_to_next": True} if cont_next else {}),
    }


def test_boundary_hyphen_policy_compounds_vs_soft_wraps_vs_suspended() -> None:
    # Compounds keep hyphen even if a stale boundary decision suggested drop_soft_hyphen
    for left, right, expected in [
        ("The non-", "Dravidian tribes", "The non-Dravidian [[FOLIO:2:2]] tribes"),
        ("The Governor-", "General spoke", "The Governor-General [[FOLIO:2:2]] spoke"),
        ("The Governor-in-", "Council ruled", "The Governor-in-Council [[FOLIO:2:2]] ruled"),
        ("Until to-", "morrow morning.", "Until to-morrow [[FOLIO:2:2]] morning."),
        ("A sub-", "assistant clerk", "A sub-assistant [[FOLIO:2:2]] clerk"),
        ("A sub-", "region survey", "A sub-region [[FOLIO:2:2]] survey"),
        ("The North-", "west Frontier", "The North-west [[FOLIO:2:2]] Frontier"),
        ("See Dharma-", "Siva texts", "See Dharma-Siva [[FOLIO:2:2]] texts"),
        ("About one-", "third remained", "About one-third [[FOLIO:2:2]] remained"),
        ("<i>Governor-</i>", "<i>General</i> spoke", "<i>Governor-General</i> [[FOLIO:2:2]] spoke"),
    ]:
        out = join_boundary_tagged_pair(
            left,
            right,
            separator=" [[FOLIO:2:2]] ",
            explicit_action="drop_soft_hyphen",
        )
        assert out == expected

    # Suspended hyphens preserve space / separator
    assert (
        join_boundary_tagged_pair("Das Münz-", "und Geldwesen", separator=" [[FOLIO:2:2]] ")
        == "Das Münz- [[FOLIO:2:2]] und Geldwesen"
    )
    assert (
        join_boundary_tagged_pair(
            "The first-", "and second-class", separator=" [[FOLIO:2:2]] ", explicit_action="drop_soft_hyphen"
        )
        == "The first- [[FOLIO:2:2]] and second-class"
    )

    # True soft wraps drop hyphen and join
    assert (
        join_boundary_tagged_pair("Notice how-", "ever the rule", separator=" [[FOLIO:2:2]] ")
        == "Notice however [[FOLIO:2:2]] the rule"
    )
    assert (
        join_boundary_tagged_pair("The sub-", "ject was clear", separator=" [[FOLIO:2:2]] ")
        == "The subject [[FOLIO:2:2]] was clear"
    )
    assert (
        join_boundary_tagged_pair("PUBLIC ADMINIS-", "TRATION REPORT", separator=" [[FOLIO:2:2]] ")
        == "PUBLIC ADMINISTRATION [[FOLIO:2:2]] REPORT"
    )
    assert (
        join_boundary_tagged_pair("The Cross-", "bill flew", separator=" ", joined_counts=Counter({"crossbill": 2}))
        == "The Crossbill flew"
    )
    assert (
        join_boundary_tagged_pair("To Narsingh-", "pur town", separator=" ", joined_counts=Counter({"narsinghpur": 2}))
        == "To Narsinghpur town"
    )
    assert decide_boundary_hyphen_action("how-", "ever") == "drop"


def test_deterministic_boundary_decision_uses_shared_policy() -> None:
    def _pair(left: str, right: str) -> str:
        dec = _deterministic_boundary_decision(
            [{"block_id": "p1", "type": "body", "plain_text": left, "continues_to_next": True}],
            [{"block_id": "p2", "type": "body", "plain_text": right, "continues_from_prev": True}],
        )
        return dec["prose_join"]["hyphen_action"]

    for l_txt, r_txt in [
        ("See to-", "morrow"),
        ("About one-", "third"),
        ("A sub-", "assistant"),
        ("The non-", "Dravidian"),
        ("Das Münz-", "und"),
    ]:
        assert _pair(l_txt, r_txt) == "keep_hard_hyphen"

    assert _pair("The govern-", "ment") == "drop_soft_hyphen"
    assert _pair("Explain how-", "ever") == "drop_soft_hyphen"


def test_footnote_seams_in_book_ast_honor_hyphen_policy(tmp_path: Path) -> None:
    repo, cfg = _setup_repo(tmp_path)
    p1 = [
        {**_blk("p0001-b0001", 1, 1, "heading", "CHAPTER I"), "heading_level": 1},
        _blk("p0001-b0002", 1, 2, "body", "Text [[NOTE:1:1]] and [[NOTE:2:2]] and [[NOTE:3:3]]."),
        # Same-page two-column footnote seam (`same_page_para_join=False` via explicit continuation)
        _blk("p0001-b0003", 1, 3, "footnote", "Note one how-", bbox=[80, 760, 460, 880], note_label="1"),
        _blk("p0001-b0004", 1, 4, "footnote", "ever ends here.", bbox=[510, 760, 900, 880], cont_prev=True),
        # Same-page continuation via same_page_para_join=True (retained compound + suspended German)
        _blk("p0001-b0005", 1, 5, "footnote", "See to-", bbox=[80, 890, 900, 920], note_label="2"),
        _blk("p0001-b0006", 1, 6, "footnote", "morrow on Münz-", bbox=[80, 925, 900, 950]),
        _blk("p0001-b0007", 1, 7, "footnote", "und Geldwesen.", bbox=[80, 955, 900, 980]),
        # Cross-page footnote continuation with stale drop_soft_hyphen trying to smash non-Dravidian
        _blk("p0001-b0008", 1, 8, "footnote", "Also non-", bbox=[80, 982, 900, 995], note_label="3", cont_next=True),
    ]
    p2 = [
        _blk("p0002-b0001", 2, 1, "footnote", "Dravidian usage.", bbox=[80, 760, 900, 850], cont_prev=True),
        _blk("p0002-b0002", 2, 2, "body", "Final sentence.", bbox=[80, 120, 900, 200]),
    ]
    ast_doc = build_book_ast(
        cfg,
        _two_page_env(p1, p2),
        continuation_decisions={
            "0001_0001": {
                "footnote_continuations": [
                    {
                        "parent_footnote_id": "p0001-b0003",
                        "continuation_footnote_id": "p0001-b0004",
                        "hyphen_action": "none",
                    }
                ]
            },
            "0001_0002": {
                "footnote_continuations": [
                    {
                        "parent_footnote_id": "p0001-b0008",
                        "continuation_footnote_id": "p0002-b0001",
                        "hyphen_action": "drop_soft_hyphen",
                    }
                ]
            },
        },
        paths=repo,
    )
    fns = {f["label"]: f["tagged_text"] for f in ast_doc["sections"][0]["footnotes"]}
    assert "however ends here." in fns["1"]
    assert "how- ever" not in fns["1"]
    assert "to-morrow on Münz- und Geldwesen." in fns["2"]
    assert "non-Dravidian [[FNFOLIO:2:2]] usage." in fns["3"]


def test_scan_checked_join_hyphen_beats_the_compound_guess() -> None:
    # speeches-writings-sarojini-naidu p. 456 -> 457 prints "Colonel Wedg-" / "wood": a soft wrap the
    # compound-head guess kept as "Wedg-wood". A scan-checked correction settles it either way.
    assert decide_boundary_hyphen_action("Colonel Wedg-", "wood and all") == "keep_joined"
    assert decide_boundary_hyphen_action("Colonel Wedg-", "wood and all", explicit_action="confirmed_drop") == "drop"
    assert decide_boundary_hyphen_action("the late how-", "ever it", explicit_action="confirmed_keep") == "keep_joined"


def test_join_hyphen_correction_reaches_the_page_break_join(tmp_path: Path) -> None:
    from akshara.core.schema import validate_data
    from akshara.proofing.corrections import apply_book_corrections

    repo, cfg = _setup_repo(tmp_path)
    p1 = [
        {**_blk("p0001-b0001", 1, 1, "heading", "CHAPTER I"), "heading_level": 1},
        _blk("p0001-b0002", 1, 2, "body", "My friends, Mr. Clynes, Colonel Wedg-"),
    ]
    p2 = [_blk("p0002-b0001", 2, 1, "body", "wood and all the other members of the Government.")]
    corr = {
        "correction_id": "join-hyphen-p0002",
        "page_number": 2,
        "block_id_hint": "p0002-b0001",
        "anchor_text": "wood and all the other members",
        "op": "set_type",
        "replacement_type": "body",
        "replacement_join_hyphen": "drop",
    }
    validate_data("correction_and_proof", {"version": "correction-v2", "book_id": "x", "corrections": [corr]})
    env = _two_page_env(p1, p2)
    env["blocks"], report = apply_book_corrections(env["blocks"], [corr])
    assert report["applied"] == 1
    decisions = {
        "0001_0002": {
            "prose_join": {
                "left_block_id": "p0001-b0002",
                "right_block_id": "p0002-b0001",
                "verdict": "join_same_paragraph",
                "hyphen_action": "drop_soft_hyphen",
            }
        }
    }
    ast_doc = build_book_ast(cfg, env, continuation_decisions=decisions, paths=repo)
    text = " ".join(n.get("tagged_text") or "" for s in ast_doc["sections"] for n in s["nodes"])
    assert "Colonel Wedgwood [[FOLIO:2:2]] and all" in text

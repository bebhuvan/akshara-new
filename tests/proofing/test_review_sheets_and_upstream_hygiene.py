from __future__ import annotations

import json
from pathlib import Path

import pymupdf as fitz

from akshara.cli import main as cli_main
from akshara.compiler.book_ast import build_book_ast
from akshara.core.config import BookConfig
from akshara.core.hashes import nfc_text
from akshara.core.paths import RepoPaths
from akshara.core.schema import validate_data
from akshara.core.tags import parse_tagged_text, render_tagged_to_markdown
from akshara.proofing.corrections import apply_book_corrections, prepare_post_correction_blocks
from akshara.proofing.review_sheets import _highlight_snippet_html, build_review_sheets
from akshara.validation.apparatus_and_integrity import (
    is_unnumbered_bibliographic_note,
    order_two_column_page_footnotes,
    validate_apparatus_and_integrity,
)
from akshara.validation.compiled_edition import count_ast_leaked_entities_and_pseudo_tags
from akshara.validation.rare_characters import validate_rare_characters


def test_html_entity_and_pseudo_tag_normalization_is_safe_and_idempotent() -> None:
    # 1. Named & hex/dec entities decode cleanly while URLs and control/PUA bytes stay untouched
    assert nfc_text("Iames Lancast[er] &amp; Iohn Middleton &#x26;c.") == "Iames Lancast[er] & Iohn Middleton &c."
    assert nfc_text("Ahmad&#x0101;b&#x0101;d &amp; B&uuml;hler 1&frac12;") == "Ahmadābād & Bühler 1½"
    assert nfc_text("https://example.org/scan?leaf=1&copy=2&amp;id=3") == (
        "https://example.org/scan?leaf=1&copy=2&amp;id=3"
    )
    assert nfc_text("bad &#xFFFD; &#x0000; &#xE001;") == "bad &#xFFFD; &#x0000; &#xE001;"

    # 2. Literal `&lt;i&gt;` never turns into an italic tag and round-trips idempotently
    tagged_lit, plain_lit, spans_lit = parse_tagged_text("Literal &lt;i&gt;tag&lt;/i&gt; vs <i>real</i>")
    assert plain_lit == "Literal <i>tag</i> vs real"
    assert [s.text for s in spans_lit] == ["real"]
    tagged_lit2, plain_lit2, spans_lit2 = parse_tagged_text(tagged_lit)
    assert tagged_lit2 == tagged_lit
    assert plain_lit2 == plain_lit
    assert spans_lit2 == spans_lit

    # 3. VLM fraction & style pseudo-tags canonicalize to Akshara's 6-tag grammar
    for raw, expected_plain in [
        ("170<math><mfrac><mn>3</mn><mn>4</mn></mfrac></math><i>d.</i>", "170 3\u20444d."),
        ("Rs. 42<mfrac><num>5</num><den>8</den></mfrac>", "Rs. 42 5\u20448"),
        ("29<formula>\\frac{1}{4}</formula> bushels", "29 1\u20444 bushels"),
        ("3<formula>\\frac 1 4 </formula> Seers", "3 1\u20444 Seers"),
        ("Copy. 2<frac>1/2</frac> pp.", "Copy. 2 1/2 pp."),
        ("pagodas 6<fraction>1/16</fraction>", "pagodas 6 1/16"),
        ("53<s-sup>1</s-sup>&#x2044;<s-sub>4</s-sub><sup>s</sup>", "53 1\u20444s"),
        ('228<sub style="display:none"> <sup>8</sup>/<sub>20</sub>', "228 8/20"),
        ("<font size=-2><i>τὸν</i></font> Co<overline>m</overline>aunder <u>H</u>azarat", "τὸν Com̄aunder H̱azarat"),
        ("observa<del>\u0303</del>c\u0303ons and <del>soe</del> voyd", "observac\u0303ons and soe voyd"),
    ]:
        canon, plain, _ = parse_tagged_text(raw)
        assert plain == expected_plain
        assert (
            count_ast_leaked_entities_and_pseudo_tags(
                {
                    "sections": [
                        {"nodes": [{"kind": "paragraph", "tagged_text": canon, "plain_text": plain}], "footnotes": []}
                    ]
                }
            )
            == 0
        )


def test_prepare_post_correction_blocks_refreshes_legacy_ir_and_hardens_fuzzy_anchor() -> None:
    raw_blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "reading_order": 1,
            "type": "table_row",
            "bbox": [100, 100, 900, 200],
            "tagged_text": "Mahm&#x016b;d | 3<math><mfrac><mn>1</mn><mn>4</mn></mfrac></math>",
            "plain_text": "Mahm&#x016b;d | 3<math><mfrac><mn>1</mn><mn>4</mn></mfrac></math>",
            "cells": [
                {"text": "Mahm&#x016b;d", "plain_text": "Mahm&#x016b;d", "colspan": 1, "rowspan": 1},
                {
                    "text": "3<math><mfrac><mn>1</mn><mn>4</mn></mfrac></math>",
                    "plain_text": "3<math><mfrac><mn>1</mn><mn>4</mn></mfrac></math>",
                    "colspan": 1,
                    "rowspan": 1,
                },
            ],
        }
    ]
    resolved, _ = prepare_post_correction_blocks(raw_blocks, [])
    assert resolved[0]["plain_text"] == "Mahmūd | 3 1\u20444"
    assert resolved[0]["cells"][0]["plain_text"] == "Mahmūd"
    assert resolved[0]["cells"][1]["plain_text"] == "3 1\u20444"

    # C-10: short (<12 char) or ambiguous fuzzy anchors without block_id_hint must fail closed
    two_blocks = [
        {
            "block_id": "p0002-b0001",
            "page_number": 2,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "Total 124",
            "plain_text": "Total 124",
        },
        {
            "block_id": "p0002-b0002",
            "page_number": 2,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "Total 128",
            "plain_text": "Total 128",
        },
    ]
    _, rep_short = apply_book_corrections(
        two_blocks,
        [
            {
                "correction_id": "c-short",
                "page_number": 2,
                "anchor_text": "Total 129",
                "op": "set_text",
                "replacement_tagged_text": "Total 120",
            }
        ],
    )
    assert rep_short["unmatched"] == 1

    ambig_blocks = [
        {
            "block_id": "p0003-b0001",
            "page_number": 3,
            "reading_order": 1,
            "type": "body",
            "tagged_text": "District assessment of Puraniya 1790",
            "plain_text": "District assessment of Puraniya 1790",
        },
        {
            "block_id": "p0003-b0002",
            "page_number": 3,
            "reading_order": 2,
            "type": "body",
            "tagged_text": "District assessment of Puraniya 1791",
            "plain_text": "District assessment of Puraniya 1791",
        },
    ]
    _, rep_ambig = apply_book_corrections(
        ambig_blocks,
        [
            {
                "correction_id": "c-ambig",
                "page_number": 3,
                "anchor_text": "District assessment of Puraniya 1799",
                "op": "set_text",
                "replacement_tagged_text": "Fixed",
            }
        ],
    )
    assert rep_ambig["unmatched"] == 1


def test_two_column_and_post_table_split_footnotes_join_without_scrambling_row_grids() -> None:
    # 1. Bibliographic detector distinguishes genuine MS keys / Note.— from prose continuations
    assert is_unnumbered_bibliographic_note("Z. means British Museum Persian MS. Or. 1641.")
    assert is_unnumbered_bibliographic_note("See Vivien de Saint-Martin, Paris, 1863, p. 197.")
    assert not is_unnumbered_bibliographic_note("See also Tod's Annals (ed. Crooke, vol. i, p. 131).")
    assert not is_unnumbered_bibliographic_note(
        "gives the date of birth as 1115, which means 'nanda-rahit' (ed. Bühler)."
    )

    # 2. Row-major horizontal short-note grid (`1  2` / `3  4`) stays untouched
    row_grid = [
        {
            "block_id": "b1",
            "page_number": 1,
            "type": "footnote",
            "note_label": "1",
            "bbox": [100, 850, 350, 865],
            "plain_text": "1 Ibid.",
        },
        {
            "block_id": "b2",
            "page_number": 1,
            "type": "footnote",
            "note_label": "2",
            "bbox": [450, 850, 700, 865],
            "plain_text": "2 Op. cit.",
        },
        {
            "block_id": "b3",
            "page_number": 1,
            "type": "footnote",
            "note_label": "3",
            "bbox": [100, 870, 350, 885],
            "plain_text": "3 Vol. ii.",
        },
        {
            "block_id": "b4",
            "page_number": 1,
            "type": "footnote",
            "note_label": "4",
            "bbox": [450, 870, 700, 885],
            "plain_text": "4 Vol. iii.",
        },
    ]
    assert [b["block_id"] for b in order_two_column_page_footnotes(row_grid)] == ["b1", "b2", "b3", "b4"]

    # 3. Column-major 2-column footnotes (with unlabelled right-column continuation emitted in Y-order) reorder & dehyphenate cleanly
    book = BookConfig(book_id="sample-fn", title="Sample", authors=["Author"], collection="indian-economic-history")
    envelope = {
        "version": "block-ir-v2",
        "book_id": "sample-fn",
        "run_id": "r1",
        "page_count": 2,
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "1", "source_page_sha256": "a" * 64},
            {"page_number": 2, "status": "extracted", "printed_folio": "2", "source_page_sha256": "b" * 64},
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 400],
                "tagged_text": "First claim<sup>1</sup> and second claim.<sup>2</sup>",
                "plain_text": "First claim1 and second claim.2",
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "footnote",
                "note_label": "1",
                "bbox": [80, 790, 420, 830],
                "tagged_text": "<sup>1</sup> Stein, Rājatar., Bk. v.",
                "plain_text": "1 Stein, Rājatar., Bk. v.",
            },
            {
                "block_id": "p0001-b0003",
                "page_number": 1,
                "reading_order": 3,
                "type": "footnote",
                "note_label": None,
                "bbox": [460, 792, 820, 845],
                "tagged_text": "tory will be found in the commentary, p. 42.",
                "plain_text": "tory will be found in the commentary, p. 42.",
            },
            {
                "block_id": "p0001-b0004",
                "page_number": 1,
                "reading_order": 4,
                "type": "footnote",
                "note_label": "2",
                "bbox": [80, 832, 420, 855],
                "tagged_text": "<sup>2</sup> Full details of Kashmīr his-",
                "plain_text": "2 Full details of Kashmīr his-",
            },
            # Page 2: table followed by numbered 2-col footnotes where col 2 has `p. 363.`
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "table_row",
                "table_role": "header",
                "bbox": [100, 100, 900, 150],
                "tagged_text": "King | Date",
                "plain_text": "King | Date",
                "cells": [{"text": "King", "plain_text": "King"}, {"text": "Date", "plain_text": "Date"}],
            },
            {
                "block_id": "p0002-b0002",
                "page_number": 2,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "data",
                "bbox": [100, 155, 900, 200],
                "tagged_text": "Plato<sup>1</sup> | 165 B.C.",
                "plain_text": "Plato1 | 165 B.C.",
                "cells": [
                    {"text": "Plato<sup>1</sup>", "plain_text": "Plato1"},
                    {"text": "165 B.C.", "plain_text": "165 B.C."},
                ],
            },
            {
                "block_id": "p0002-b0003",
                "page_number": 2,
                "reading_order": 3,
                "type": "footnote",
                "note_label": "1",
                "bbox": [100, 700, 440, 730],
                "tagged_text": "<sup>1</sup> The letters on Plato's coin are",
                "plain_text": "1 The letters on Plato's coin are",
            },
            {
                "block_id": "p0002-b0004",
                "page_number": 2,
                "reading_order": 4,
                "type": "footnote",
                "note_label": None,
                "bbox": [480, 700, 880, 740],
                "tagged_text": "interpreted as signifying 165 B.C., p. 363.",
                "plain_text": "interpreted as signifying 165 B.C., p. 363.",
            },
        ],
    }
    assert validate_apparatus_and_integrity(envelope["pages"], envelope["blocks"]) == []
    ast_doc = build_book_ast(book, envelope)
    fns = [fn for sec in ast_doc["sections"] for fn in sec["footnotes"]]
    assert len(fns) == 3
    assert "Full details of Kashmīr history will be found" in fns[1]["tagged_text"]
    assert "The letters on Plato's coin are interpreted as signifying 165 B.C., p. 363." in fns[2]["tagged_text"]
    assert all(not fn["is_unlinked"] for fn in fns)


def test_rare_characters_strips_superscript_callouts() -> None:
    blocks = [
        {
            "block_id": "p0001-b0001",
            "page_number": 1,
            "type": "body",
            "tagged_text": "Arrived at Taïz,<sup>1</sup> with callout<sup>á</sup>.",
            "plain_text": "Arrived at Taïz,1 with calloutá.",
        }
    ]
    items = validate_rare_characters(blocks)
    assert len(items) == 1
    assert "'Taïz,'" in items[0].message
    assert "Taïz,1" not in items[0].message


def test_review_sheets_cli_and_stream_filtering(tmp_path: Path) -> None:
    (tmp_path / "collections").mkdir()
    (tmp_path / "collections" / "indian-economic-history.toml").write_text(
        'slug = "indian-economic-history"\ntitle = "IEH"\n', encoding="utf-8"
    )
    bdir = tmp_path / "books" / "demo-ledger"
    bdir.mkdir(parents=True)
    pdf_path = tmp_path / "sources" / "demo-ledger.originals.pdf"
    pdf_path.parent.mkdir(parents=True)

    # Create a real 2-page PDF with PyMuPDF so 400-DPI WebP cropping is exercised end-to-end
    doc = fitz.open()
    for txt in ("Page 1 prose Jahāngġr", "Page 2 table 100 200 350"):
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((72, 120), txt, fontsize=14)
    doc.save(pdf_path)
    doc.close()

    (bdir / "book.toml").write_text(
        '[book]\nbook_id = "demo-ledger"\ntitle = "Demo Ledger"\nauthors = ["Author"]\n'
        'collection = "indian-economic-history"\nactive_run_id = "r1"\n\n'
        '[source]\nsource_pdf = "sources/demo-ledger.originals.pdf"\n'
        'archive_id = "demo_ia_id"\n',
        encoding="utf-8",
    )

    rdir = tmp_path / "workspace" / "runs" / "demo-ledger" / "r1"
    (rdir / "ir").mkdir(parents=True)
    (rdir / "evidence").mkdir(parents=True)
    ir_payload = {
        "version": "block-ir-v2",
        "book_id": "demo-ledger",
        "run_id": "r1",
        "page_count": 2,
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "1", "source_page_sha256": "1" * 64},
            {"page_number": 2, "status": "extracted", "printed_folio": "2", "source_page_sha256": "2" * 64},
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 800, 220],
                "tagged_text": "Encloses Jahāngġr’s <unclear>firman</unclear> of 1618.",
                "plain_text": "Encloses Jahāngġr’s firman of 1618.",
            },
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "table_row",
                "table_role": "header",
                "bbox": [80, 100, 800, 140],
                "tagged_text": "Item | Rs.",
                "plain_text": "Item | Rs.",
                "cells": [{"text": "Item", "plain_text": "Item"}, {"text": "Rs.", "plain_text": "Rs."}],
            },
            {
                "block_id": "p0002-b0002",
                "page_number": 2,
                "reading_order": 2,
                "type": "table_row",
                "table_role": "data",
                "bbox": [80, 145, 800, 185],
                "tagged_text": "Cloth | 180",
                "plain_text": "Cloth | 180",
                "cells": [{"text": "Cloth", "plain_text": "Cloth"}, {"text": "180", "plain_text": "180"}],
            },
            {
                "block_id": "p0002-b0003",
                "page_number": 2,
                "reading_order": 3,
                "type": "table_row",
                "table_role": "data",
                "bbox": [80, 190, 800, 230],
                "tagged_text": "Indigo | 200",
                "plain_text": "Indigo | 200",
                "cells": [{"text": "Indigo", "plain_text": "Indigo"}, {"text": "200", "plain_text": "200"}],
            },
            {
                "block_id": "p0002-b0004",
                "page_number": 2,
                "reading_order": 4,
                "type": "table_row",
                "table_role": "total",
                "bbox": [80, 235, 800, 275],
                "tagged_text": "Total | 300",
                "plain_text": "Total | 300",
                "cells": [{"text": "Total", "plain_text": "Total"}, {"text": "300", "plain_text": "300"}],
            },
        ],
    }
    (rdir / "ir" / "blocks.json").write_text(json.dumps(ir_payload), encoding="utf-8")
    # 1 prose witness diff (must be filtered OUT) + 1 flagged-table witness diff (must be kept IN)
    (rdir / "evidence" / "witness_numeric_diffs.json").write_text(
        json.dumps(
            {
                "findings": [
                    {
                        "page_number": 1,
                        "block_id": "p0001-b0001",
                        "extracted_number": "1618",
                        "witness_candidates": ["1619"],
                    },
                    {
                        "page_number": 2,
                        "block_id": "p0002-b0002",
                        "extracted_number": "180",
                        "witness_candidates": ["100"],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    assert cli_main(["--root", str(tmp_path), "review-sheets", "demo-ledger"]) == 0
    paths = RepoPaths.from_root(tmp_path)
    out_dir = paths.workspace_dir / "builds" / "review_sheets" / "demo-ledger" / "r1"
    manifest = json.loads((out_dir / "review_sheet.json").read_text(encoding="utf-8"))
    assert manifest["counts"]["open_hotspots"] >= 2  # unclear_ink_span + table_total_mismatch (+ script_anomaly/rare)
    assert manifest["counts"]["rare_characters"] >= 1
    assert manifest["counts"]["flagged_table_witness_diffs"] == 1
    assert manifest["counts"]["total_raw_witness_diffs_on_disk"] == 2
    assert manifest["counts"]["crops_rendered"] >= 2
    html_txt = (out_dir / "index.html").read_text(encoding="utf-8")
    assert "Jahāngġr’s" in html_txt
    assert "https://archive.org/details/demo_ia_id/page/n0/mode/1up" in html_txt

    # Graceful no-crops mode
    no_crop_info = build_review_sheets(
        "demo-ledger", out_dir=tmp_path / "no_crops_sheet", render_crops=False, paths=paths
    )
    assert no_crop_info["counts"]["crops_rendered"] == 0
    assert '<mark class="hl-unclear">firman</mark>' in html_txt
    assert 'data-btype="table_row"' in html_txt
    assert "op: 'set_cells'" in html_txt


def test_adversarial_regressions_nfc_spans_entities_pseudo_tags_and_highlights() -> None:
    # 1. Multi-pass `&amp;amp;amp;` converges and URL spans stay accurate after earlier entity contractions
    assert nfc_text("&amp;amp;amp;") == "&"
    assert nfc_text("A &amp; B &amp; C &amp; D &amp; E &amp; F https://x.io/?&amp;=1") == (
        "A & B & C & D & E & F https://x.io/?&amp;=1"
    )
    assert nfc_text("&amp;&amp;&amp;&amp;&amp; https://x.io/?a=1&copy;=2") == "&&&&& https://x.io/?a=1&copy;=2"

    # 2. Literal pseudo-tags / HTML tags decoded from `&lt;...&gt;` round-trip idempotently and never inject raw Markdown HTML
    for lit_in in (
        "&lt;font&gt;x&lt;/font&gt;",
        "&lt;br&gt;",
        "&lt;math&gt;y&lt;/math&gt;",
        "&lt;u&gt;a&lt;/u&gt;",
        "&lt;script&gt;alert(1)&lt;/script&gt;",
    ):
        t1, p1, s1 = parse_tagged_text(lit_in)
        t2, p2, s2 = parse_tagged_text(t1)
        assert (t2, p2, s2) == (t1, p1, s1)
        md = render_tagged_to_markdown(t1)
        assert "<script>" not in md and "<font>" not in md

    # 3. Post-NFC StyleSpan offset alignment when combining marks compose across a tag boundary
    t_comb1, p_comb1, _ = parse_tagged_text("e<i>\u0301</i>x")
    assert p_comb1 == "éx"
    assert t_comb1 == "éx"

    t_comb2, p_comb2, _ = parse_tagged_text("<i>s</i>&#803;ankara and <b>bold</b>")
    assert p_comb2 == "ṣankara and bold"
    assert "<b>bold</b>" in t_comb2

    t_comb3, p_comb3, _ = parse_tagged_text("a<i>\u0301b</i>c <b>X</b>")
    assert p_comb3 == "ábc X"
    assert t_comb3 == "á<i>b</i>c <b>X</b>"

    # 4. Unclosed CSS-attributed `<sub style=...>` / `<sup align=...>` must not create runaway 600-char spans
    t_unclosed, p_unclosed, sp_unclosed = parse_tagged_text(
        '57<sub style="font-size:0.6em;">12<sup style="font-size:0.6em;">5. Of this they hope to receive 45,000 rials.'
    )
    assert sp_unclosed == []
    assert "<sub>" not in t_unclosed and "<sup>" not in t_unclosed
    assert "Of this they hope" in p_unclosed

    # 5. Ambiguous 3-tag `<tfrac>` or `1/1` `<mfrac>` fails closed to `<unclear>` instead of fabricating numbers
    t_ambig, _, sp_ambig = parse_tagged_text("1<tfrac>1</tfrac><tfrac>7</tfrac><tfrac>8</tfrac>")
    assert any(s.style == "unclear" for s in sp_ambig)
    assert "<unclear>" in t_ambig
    t_dup, _, sp_dup = parse_tagged_text("2<mfrac>1</mfrac><mfrac>1</mfrac> pp.")
    assert any(s.style == "unclear" for s in sp_dup)
    assert "<unclear>" in t_dup

    # 6. Multi-char `<u>` and `<overline>`
    t_u, p_u, _ = parse_tagged_text("<u>emphasis</u> and <overline>ab</overline>")
    assert t_u == "<i>emphasis</i> and āb̄"
    assert p_u == "emphasis and āb̄"

    # 7. `_highlight_snippet_html` highlights `<unclear>`, styled words (`<i>qabġl</i>`), and never corrupts HTML attributes/tags
    hl = _highlight_snippet_html(
        "A &amp; B <i>qabġl</i> <unclear>faded</unclear>",
        ["em", "span", "class", "title", "unclear", "in", "scan", "amp", "qabġl"],
    )
    assert '<mark class="hl-unclear">faded</mark>' in hl
    assert '<em><mark class="hl-focus">qabġl</mark></em>' in hl
    assert "&<mark" not in hl and "<<mark" not in hl

    # 8. `validate_rare_characters` preserves French ordinal superscripts like `1<sup>ère</sup>`
    rare_fr = validate_rare_characters(
        [{"block_id": "b1", "page_number": 1, "type": "body", "tagged_text": "La 1<sup>ère</sup> édition."}]
    )
    assert any("è" in it.message for it in rare_fr)


def test_mid_page_continues_from_prev_footnote_is_not_hijacked_to_previous_page() -> None:
    book = BookConfig(book_id="fn-hijack", title="Sample", authors=["Author"], collection="indian-economic-history")
    envelope = {
        "version": "block-ir-v2",
        "book_id": "fn-hijack",
        "run_id": "r1",
        "page_count": 2,
        "pages": [
            {"page_number": 1, "status": "extracted", "printed_folio": "283", "source_page_sha256": "1" * 64},
            {"page_number": 2, "status": "extracted", "printed_folio": "284", "source_page_sha256": "2" * 64},
        ],
        "blocks": [
            {
                "block_id": "p0001-b0001",
                "page_number": 1,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 400],
                "tagged_text": "Prior page prose.<sup>1</sup>",
                "plain_text": "Prior page prose.1",
            },
            {
                "block_id": "p0001-b0002",
                "page_number": 1,
                "reading_order": 2,
                "type": "footnote",
                "note_label": "1",
                "bbox": [80, 820, 880, 860],
                "tagged_text": "<sup>1</sup> Complete note on page 283.",
                "plain_text": "1 Complete note on page 283.",
            },
            {
                "block_id": "p0002-b0001",
                "page_number": 2,
                "reading_order": 1,
                "type": "body",
                "bbox": [80, 100, 900, 400],
                "tagged_text": "Next page prose<sup>1</sup> and second claim.<sup>2</sup>",
                "plain_text": "Next page prose1 and second claim.2",
            },
            {
                "block_id": "p0002-b0002",
                "page_number": 2,
                "reading_order": 2,
                "type": "footnote",
                "note_label": "1",
                "bbox": [80, 780, 440, 805],
                "tagged_text": "<sup>1</sup> Syriac—Habbān; Greek—᾿Aβ-",
                "plain_text": "1 Syriac—Habbān; Greek—᾿Aβ-",
            },
            {
                "block_id": "p0002-b0003",
                "page_number": 2,
                "reading_order": 3,
                "type": "footnote",
                "note_label": None,
                "continues_from_prev": True,
                "bbox": [480, 780, 880, 815],
                "tagged_text": "Gundaforus, or Gundoforus.",
                "plain_text": "Gundaforus, or Gundoforus.",
            },
            {
                "block_id": "p0002-b0004",
                "page_number": 2,
                "reading_order": 4,
                "type": "footnote",
                "note_label": None,
                "continues_from_prev": True,
                "bbox": [80, 806, 440, 830],
                "tagged_text": "βάνης; Latin—Abban or Abbanes.",
                "plain_text": "βάνης; Latin—Abban or Abbanes.",
            },
            {
                "block_id": "p0002-b0005",
                "page_number": 2,
                "reading_order": 5,
                "type": "footnote",
                "note_label": "2",
                "bbox": [80, 832, 440, 865],
                "tagged_text": "<sup>2</sup> Known in Latin,",
                "plain_text": "2 Known in Latin,",
            },
        ],
    }
    ast_doc = build_book_ast(book, envelope)
    fns = [fn for sec in ast_doc["sections"] for fn in sec["footnotes"]]
    assert len(fns) == 3
    assert fns[0]["tagged_text"] == "Complete note on page 283."
    assert "βάνης; Latin—Abban" in fns[1]["tagged_text"]
    assert "Known in Latin, Gundaforus, or Gundoforus." in fns[2]["tagged_text"]


def test_short_anchor_cannot_reanchor_a_correction_onto_another_block() -> None:
    # Real case (famines-and-land-assessments p. 25, 2026-11-23): a drop_residue written for a stray
    # "3" beside block b0003 in an earlier run. After re-extraction b0003 is the chapter heading and the
    # stray mark is gone, so the 1-character anchor fell through to the only block containing a "3" --
    # the chapter's opening paragraph ("130 years") -- and deleted it from every format.
    page = [
        {"block_id": "p0025-b0001", "page_number": 25, "type": "heading", "plain_text": "OPEN LETTERS TO LORD CURZON"},
        {"block_id": "p0025-b0003", "page_number": 25, "type": "heading", "plain_text": "FAMINES IN INDIA"},
        {
            "block_id": "p0025-b0004",
            "page_number": 25,
            "type": "body",
            "plain_text": "The Reports of the Indian Famine Commissions, published in 1880 and in 1898, tell a "
            "melancholy tale. ... we have a sad record of twenty-two famines within a period of 130 years.",
        },
    ]
    for blk in page:
        blk["tagged_text"] = blk["plain_text"]
    drop = {
        "correction_id": "scan-check-2026-11-15-p0025-b0003",
        "page_number": 25,
        "block_id_hint": "p0025-b0003",
        "anchor_text": "3",
        "op": "drop_residue",
    }
    resolved, report = apply_book_corrections(page, [drop])
    assert report["unmatched"] == 1
    assert [b["type"] for b in resolved] == ["heading", "heading", "body"]

    # Same bug through the block id: after re-extraction the hinted id can point at a different block
    # (religion-of-the-veda `canon-p0017-b0007-drop`, anchor "v"). A short anchor must be the block's
    # opening words, and a short destructive anchor must match the whole block.
    para = {
        "block_id": "p0017-b0007",
        "page_number": 17,
        "type": "body",
        "plain_text": "The Vedic gods have been studied",
        "tagged_text": "The Vedic gods have been studied",
    }
    _, rep_v = apply_book_corrections(
        [para], [{**drop, "page_number": 17, "block_id_hint": "p0017-b0007", "anchor_text": "v"}]
    )
    assert rep_v["unmatched"] == 1
    _, rep_prefix_drop = apply_book_corrections(
        [para], [{**drop, "page_number": 17, "block_id_hint": "p0017-b0007", "anchor_text": "The Vedic"}]
    )
    assert rep_prefix_drop["unmatched"] == 1
    fix = {
        "correction_id": "c-fix",
        "page_number": 17,
        "block_id_hint": "p0017-b0007",
        "anchor_text": "The Vedic",
        "op": "set_text",
        "replacement_tagged_text": "The Vedic gods have been studied.",
    }
    _, rep_prefix_fix = apply_book_corrections([para], [fix])
    assert rep_prefix_fix["applied"] == 1

    # The block id still wins when it matches, so short anchors on the intended block keep working.
    page_with_mark = [
        *page,
        {"block_id": "p0025-b0005", "page_number": 25, "type": "body", "plain_text": "3", "tagged_text": "3"},
    ]
    _, ok = apply_book_corrections(page_with_mark, [{**drop, "block_id_hint": "p0025-b0005"}])
    assert ok["applied"] == 1


def test_correction_can_declare_a_cross_page_paragraph_continuation() -> None:
    # early-travels-in-india-1583-1619 p. 27: "…at any place of importance. From" (p. 26) continues with
    # "Golconda they started…", which starts with a capital, so only a scan-checked correction can say so.
    page = [
        {
            "block_id": "p0027-b0003",
            "page_number": 27,
            "type": "body",
            "tagged_text": "Golconda they started for the court of the Mughal Emperor",
            "plain_text": "Golconda they started for the court of the Mughal Emperor",
            "continues_from_prev": False,
        }
    ]
    corr = {
        "correction_id": "c-join",
        "page_number": 27,
        "block_id_hint": "p0027-b0003",
        "anchor_text": "Golconda they started for the court",
        "op": "set_type",
        "replacement_type": "body",
        "replacement_continues_from_prev": True,
    }
    validate_data("correction_and_proof", {"version": "correction-v2", "book_id": "x", "corrections": [corr]})
    resolved, report = apply_book_corrections(page, [corr])
    assert report["applied"] == 1
    assert resolved[0]["continues_from_prev"] is True


def test_empty_anchor_may_only_remove_an_empty_block() -> None:
    # Gemini review: an empty anchor skipped every check, so a drop_residue with a stale block id could
    # remove any block. The one real case (gazetteer vol-03 p. 470) drops an all-blank table row.
    blank = {
        "block_id": "p0470-b0007",
        "page_number": 470,
        "type": "table_row",
        "plain_text": "| | | |",
        "tagged_text": "| | | |",
    }
    para = {
        "block_id": "p0470-b0007",
        "page_number": 470,
        "type": "body",
        "plain_text": "Real text here.",
        "tagged_text": "Real text here.",
    }
    drop = {
        "correction_id": "c",
        "page_number": 470,
        "block_id_hint": "p0470-b0007",
        "anchor_text": "",
        "op": "drop_residue",
    }
    assert apply_book_corrections([blank], [drop])[1]["applied"] == 1
    assert apply_book_corrections([para], [drop])[1]["unmatched"] == 1

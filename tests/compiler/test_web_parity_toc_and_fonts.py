"""Tests for F3.2, F3.3, F3.4, F2.2, F2.4, and F2.5:
- `core/tags.py` all-small-caps `<span class="sca">` and Perso-Arabic/Hebrew `<bdi dir="rtl">` parity
- Vendored SIL OFL 1.1 Noto multi-script & paleographic fonts + conditional WOFF2 subsetting (`house_type.py`)
- Editorial Web Reader & Hugo fine-press parity (fonts, `.sca`, opening small caps, `↑1 ↑2` multi-backlinks, colophon, dark mode)
- Printed frontmatter `toc_entry` hyperlinking (`toc_links.py`) across HTML, EPUB 3, Web, Hugo, and Typst helper
- `reading_edition.py` / `reading_quotes.py`: `split_display_title` label casing, heading-note hoisting,
  title-leaf vs prefatory `"Frontmatter"`, marginal running-quote healing, and glossary hanging entries.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from fontTools.ttLib import TTFont

from akshara.compiler.house_type import (
    aux_font_face_css,
    noto_font_dir,
    noto_font_files,
    subset_aux_woff2,
    subset_woff2,
)
from akshara.compiler.reading_edition import build_reading_edition, split_display_title
from akshara.compiler.reading_html import chapter_html
from akshara.compiler.render_epub import render_epub3
from akshara.compiler.render_hugo import render_hugo_edition
from akshara.compiler.render_markdown import render_scholarly_markdown
from akshara.compiler.render_onepage import render_onepage_html
from akshara.compiler.render_web import render_web_edition
from akshara.compiler.toc_links import (
    collect_toc_folio_targets,
    parse_printed_toc_line,
    render_printed_toc_html,
    render_printed_toc_typst,
)
from akshara.core.tags import render_tagged_to_html
from akshara.validation.compiled_edition import validate_compiled_edition


def test_tags_all_small_caps_and_rtl_bidi_isolation() -> None:
    # All-uppercase alphabetic <sc> spans emit class="sca", while mixed/lower/numeric stay class="sc"
    assert render_tagged_to_html("<sc>CHAPTER</sc> and <sc>ADAWLUT</sc>") == (
        '<span class="sca">CHAPTER</span> and <span class="sca">ADAWLUT</span>'
    )
    assert render_tagged_to_html("<sc>After</sc>, <sc>Romesh Dutt</sc>, <sc>b.c.</sc>, <sc>1857</sc>") == (
        '<span class="sc">After</span>, <span class="sc">Romesh Dutt</span>, '
        '<span class="sc">b.c.</span>, <span class="sc">1857</span>'
    )

    # Hebrew (`india-what-can-it-teach-us`: מָנֶה) and Perso-Arabic runs gain <bdi dir="rtl">
    plain_rtl = render_tagged_to_html("Weight of מָנֶה and دارالاسلام in trade.")
    assert '<bdi dir="rtl">מָנֶה</bdi>' in plain_rtl
    assert '<bdi dir="rtl">دارالاسلام</bdi>' in plain_rtl

    styled_rtl = render_tagged_to_html("<i>The word</i> מָנֶה<sup>[[NOTE:fn1:1:א]]</sup>", xhtml=True)
    ET.fromstring(f"<p>{styled_rtl.replace('[[NOTE:fn1:1:א]]', '*')}</p>".encode())
    assert '<bdi dir="rtl">מָנֶה</bdi>' in styled_rtl
    # Placeholder tokens must remain intact for downstream Web/Hugo regex substitution
    assert "[[NOTE:fn1:1:א]]" in styled_rtl


def test_vendored_ofl_noto_fonts_and_conditional_aux_subsetting(tmp_path: Path) -> None:
    ndir = noto_font_dir()
    assert (ndir / "OFL.txt").is_file()
    files = noto_font_files()
    assert set(files) == {
        "noto-serif",
        "noto-devanagari",
        "noto-bengali",
        "noto-gujarati",
        "noto-tamil",
        "noto-arabic",
        "noto-hebrew",
    }
    for path in files.values():
        assert path.is_file()
        tt = TTFont(str(path))
        lic_text = " ".join(r.toUnicode() for r in tt["name"].names if r.nameID in (13, 14))
        assert "OFL" in lic_text or "Open Font License" in lic_text

    # Backwards-compatible subset_woff2
    eb_cuts = subset_woff2("Pure English and IAST Rāṣṭrakūṭa ṛ ṣ ṭ ḍ ṇ ḥ ṃ ṁ μαλαβαθρον")
    assert set(eb_cuts) == {"normal", "italic"}
    # Pure English/IAST/Greek books produce ZERO extra aux font subsets!
    assert subset_aux_woff2("Pure English and IAST Rāṣṭrakūṭa ṛ ṣ ṭ ḍ ṇ ḥ ṃ ṁ μαλαβαθρον") == {}

    # Paleographic / Record Type (`eic-first-letter-book-1600-1619`: ꝭ U+A76D, ꝓ U+A753, o͠r U+0360)
    paleo = subset_aux_woff2("paid 10 ℔ and ꝭ and ꝓ and o͠r")
    assert set(paleo) == {"noto-serif"}
    assert paleo["noto-serif"][:4] == b"wOF2" and len(paleo["noto-serif"]) < 24_000

    # Multi-script subsets (`indian-shipping`, `etheridge-1868`, `india-what-can-it-teach-us`, Tamil, Arabic)
    multi = subset_aux_woff2("धर्मशाला নৌকা દુકાળ தமிழ் دارالاسلام מָנֶה")
    assert set(multi) == {
        "noto-devanagari",
        "noto-bengali",
        "noto-gujarati",
        "noto-tamil",
        "noto-arabic",
        "noto-hebrew",
    }
    for raw in multi.values():
        assert raw[:4] == b"wOF2" and 500 < len(raw) < 28_000

    css = aux_font_face_css({"noto-devanagari": "fonts/noto-devanagari.woff2"})
    assert 'font-family:"Noto Serif Devanagari"' in css
    assert 'url("fonts/noto-devanagari.woff2") format("woff2")' in css

    # Verify EPUB, One-Page HTML, and Web Reader emit zero extra fonts for pure English and exact subsets for multi-script
    pure_doc = build_reading_edition(
        {
            "book_id": "pure-en",
            "edition_tier": "machine_checked",
            "metadata": {"title": "Pure English Work", "authors": ["Author"], "language": "en"},
            "quality_summary": {"readiness": {}},
            "sections": [
                {
                    "section_id": "s1",
                    "slug": "01-ch",
                    "kind": "chapter",
                    "title": "Chapter I: Trade",
                    "start_page": 1,
                    "end_page": 1,
                    "nodes": [{"kind": "paragraph", "tagged_text": "Plain English & Rāṣṭrakūṭa."}],
                    "footnotes": [],
                }
            ],
        }
    )
    render_web_edition(
        pure_doc, tmp_path / "pure_web", has_pdf=False, has_datasets=False, has_epub=False, has_ast_json=False
    )
    pure_fonts = sorted(p.name for p in (tmp_path / "pure_web" / "assets" / "fonts").glob("*.woff2"))
    assert pure_fonts == ["garamond-italic.woff2", "garamond-normal.woff2"]

    indic_doc = build_reading_edition(
        {
            "book_id": "indic-paleo",
            "collection": "general-heritage",
            "edition_tier": "machine_checked",
            "metadata": {"title": "Multi-Script Work", "authors": ["Author"], "language": "en"},
            "quality_summary": {"readiness": {}},
            "sections": [
                {
                    "section_id": "s1",
                    "slug": "01-ch",
                    "kind": "chapter",
                    "title": "Chapter I: Scripts",
                    "start_page": 1,
                    "end_page": 1,
                    "nodes": [
                        {
                            "kind": "paragraph",
                            "page_number": 1,
                            "printed_folio": "1",
                            "tagged_text": "Devanagari धर्म, Gujarati દુકાળ, Record ꝭ, Hebrew מָנֶה.",
                        }
                    ],
                    "footnotes": [],
                }
            ],
        }
    )
    ed_root = tmp_path / "indic_ed"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    (ed_root / "book_ast.json").write_text(json.dumps(indic_doc), encoding="utf-8")
    render_scholarly_markdown(indic_doc, ed_root / "markdown" / "indic-paleo.md")
    render_epub3(indic_doc, ed_root / "epub" / "indic-paleo.epub")
    render_onepage_html(indic_doc, ed_root / "html" / "indic-paleo.html")
    render_web_edition(indic_doc, ed_root / "web", has_pdf=False, has_datasets=False, has_tei=False)

    with zipfile.ZipFile(ed_root / "epub" / "indic-paleo.epub") as zf:
        names = set(zf.namelist())
        assert "EPUB/fonts/noto-devanagari.woff2" in names
        assert "EPUB/fonts/noto-gujarati.woff2" in names
        assert "EPUB/fonts/noto-serif.woff2" in names
        assert "EPUB/fonts/noto-hebrew.woff2" in names
        assert "EPUB/fonts/noto-tamil.woff2" not in names
        opf = zf.read("EPUB/package.opf").decode("utf-8")
        assert 'href="fonts/noto-devanagari.woff2"' in opf

    op_txt = (ed_root / "html" / "indic-paleo.html").read_text(encoding="utf-8")
    assert 'font-family:"Noto Serif Devanagari"' in op_txt

    web_css = (ed_root / "web" / "editorial.css").read_text(encoding="utf-8")
    assert 'url("assets/fonts/garamond-normal.woff2")' in web_css
    assert 'url("assets/fonts/noto-devanagari.woff2")' in web_css
    val = validate_compiled_edition(ed_root, check_datasets=False)
    assert val["ok"], val["errors"]


def test_web_and_hugo_fine_press_parity(tmp_path: Path) -> None:
    master = {
        "book_id": "fine-press-web",
        "collection": "general-heritage",
        "edition_tier": "machine_checked",
        "metadata": {
            "title": "Essays on Indian Shipping",
            "authors": ["Radhakumud Mookerji"],
            "publication_year": 1912,
            "imprint": "Longmans, Green & Co.",
            "archive_id": "indianshipping00mook",
            "language": "en",
        },
        "quality_summary": {"readiness": {"extracted_page_count": 10, "reread_page_count": 10}},
        "sections": [
            {
                "section_id": "sec-01",
                "slug": "01-frontmatter",
                "kind": "frontmatter",
                "title": "Frontmatter",
                "start_page": 1,
                "end_page": 1,
                "nodes": [{"kind": "paragraph", "tagged_text": "Title leaf line."}],
                "footnotes": [],
            },
            {
                "section_id": "sec-02",
                "slug": "02-chapter-iii",
                "kind": "chapter",
                "title": "CHAPTER III: THE MAURYA ADMIRALTY.",
                "start_page": 2,
                "end_page": 3,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 2, "printed_folio": "14"},
                    {
                        "kind": "paragraph",
                        "tagged_text": (
                            "The superintendent of ships<sup>[[NOTE:sec-02-fn-001:1:1]]</sup> "
                            "regulated <sc>NAVAL</sc> duties<sup>[[NOTE:sec-02-fn-001:2:1]]</sup>."
                        ),
                    },
                ],
                "footnotes": [
                    {
                        "note_id": "sec-02-fn-001",
                        "label": "1",
                        "page_number": 2,
                        "printed_folio": "14",
                        "tagged_text": "<i>Arthaśāstra</i>, Book II, ch. 28.",
                    }
                ],
            },
            {
                "section_id": "sec-03",
                "slug": "03-glossary",
                "kind": "backmatter",
                "title": "Glossary of Terms",
                "start_page": 4,
                "end_page": 4,
                "nodes": [
                    {"kind": "paragraph", "tagged_text": "<sc>ADAWLUT</sc>.—A court of justice."},
                ],
                "footnotes": [],
            },
        ],
    }
    rd = build_reading_edition(
        master, front={"scan": {"archive_id": "indianshipping00mook", "holding_library": "Cornell"}}
    )
    ed_root = tmp_path / "ed"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    (ed_root / "book_ast.json").write_text(json.dumps(master), encoding="utf-8")
    render_scholarly_markdown(master, ed_root / "markdown" / "fine-press-web.md")
    render_onepage_html(rd, ed_root / "html" / "fine-press-web.html")
    render_epub3(rd, ed_root / "epub" / "fine-press-web.epub")
    render_web_edition(rd, ed_root / "web", has_pdf=False, has_datasets=False, has_tei=False)
    render_hugo_edition(rd, ed_root / "web" / "hugo", edition_date="2026-12-02")

    css = (ed_root / "web" / "editorial.css").read_text(encoding="utf-8")
    assert ".sca" in css and "all-small-caps" in css
    assert "prefers-color-scheme: dark" in css

    landing = (ed_root / "web" / "index.html").read_text(encoding="utf-8")
    # Shouting ALL-CAPS split cleanly on landing TOC
    assert "Chapter III" in landing and "The Maurya Admiralty" in landing
    assert "CHAPTER III: THE MAURYA ADMIRALTY." not in landing
    # Title-leaf frontmatter labeled "Original Title Leaf" in TOC
    assert "Original Title Leaf" in landing
    # Front-pages About Akshara & Source provenance rendered on landing page
    assert "Cornell" in landing and "Internet Archive" in landing

    ch_html = (ed_root / "web" / "chapters" / "02-chapter-iii.html").read_text(encoding="utf-8")
    # Opening small caps applied to chapter opening paragraph
    assert '<span class="sc">The superintendent of</span>' in ch_html
    # All-caps <sc>NAVAL</sc> gets class="sca"
    assert '<span class="sca">NAVAL</span>' in ch_html
    # Multi-cited footnote emits ↑1 and ↑2 backlinks!
    assert "↑1</a>" in ch_html and "↑2</a>" in ch_html

    gl_html = (ed_root / "web" / "chapters" / "03-glossary.html").read_text(encoding="utf-8")
    assert 'class="glossary-entry"' in gl_html
    assert '<span class="sca">ADAWLUT</span>' in gl_html

    hugo_ch = (ed_root / "web" / "hugo" / "chapters" / "02-chapter-iii.md").read_text(encoding="utf-8")
    assert "↑1</a>" in hugo_ch and "↑2</a>" in hugo_ch

    val = validate_compiled_edition(ed_root, check_datasets=False)
    assert val["ok"], val["errors"]


def test_printed_toc_links_and_synopsis_guards(tmp_path: Path) -> None:
    sections = [
        {
            "slug": "01-contents",
            "kind": "contents",
            "title": "Contents",
            "start_page": 3,
            "end_page": 4,
            "printed_start_folio": "v",
            "nodes": [
                {"kind": "page_anchor", "page_number": 3, "printed_folio": "v"},
                {"kind": "toc_entry", "tagged_text": "FOREWORD . . . . . . . vii"},
                {"kind": "toc_entry", "tagged_text": "Introduction .. ix—xii"},
                {"kind": "toc_entry", "tagged_text": "I. <sc>The Dutt Family</sc> . . . 1"},
                {"kind": "toc_entry", "tagged_text": "<sc>II</sc> Ranade's Influence ... ... 6--12"},
                # Synopsis & non-target lines MUST stay untouched plain .toc lines!
                {
                    "kind": "toc_entry",
                    "tagged_text": (
                        "Bábar’s invasion of India (1526), 1; Akbar’s reign, 1–5; "
                        "banishment of Bahádur Sháh in the Mutiny of 1857, 6; materials for reference, 6."
                    ),
                },
                {"kind": "toc_entry", "tagged_text": "Reflections on the Events of 1857"},
                {"kind": "toc_entry", "tagged_text": "CHAPTER IV"},
                {"kind": "toc_entry", "tagged_text": "<sc>Portrait</sc> . . . <i>Frontispiece</i>"},
            ],
            "footnotes": [],
        },
        {
            "slug": "02-foreword",
            "kind": "preface",
            "title": "Foreword",
            "start_page": 5,
            "end_page": 6,
            "printed_start_folio": "vii",
            "nodes": [
                {"kind": "page_anchor", "page_number": 5, "printed_folio": "vii"},
                {"kind": "paragraph", "tagged_text": "Foreword prose."},
            ],
            "footnotes": [],
        },
        {
            "slug": "03-intro",
            "kind": "introduction",
            "title": "Introduction",
            "start_page": 7,
            "end_page": 10,
            "printed_start_folio": "ix",
            "nodes": [
                {"kind": "page_anchor", "page_number": 7, "printed_folio": "ix"},
                {"kind": "paragraph", "tagged_text": "Intro prose."},
            ],
            "footnotes": [],
        },
        {
            "slug": "04-ch1",
            "kind": "chapter",
            "title": "Chapter I: The Dutt Family",
            "start_page": 11,
            "end_page": 15,
            "printed_start_folio": "1",
            "nodes": [
                {"kind": "page_anchor", "page_number": 11, "printed_folio": "1"},
                {"kind": "paragraph", "tagged_text": "Chapter 1 prose."},
            ],
            "footnotes": [],
        },
        {
            "slug": "05-ch2",
            "kind": "chapter",
            "title": "Chapter II: Ranade",
            "start_page": 16,
            "end_page": 22,
            "printed_start_folio": "6",
            "nodes": [
                {"kind": "page_anchor", "page_number": 16, "printed_folio": "6"},
                {"kind": "paragraph", "tagged_text": "Chapter 2 prose."},
            ],
            "footnotes": [],
        },
        {
            "slug": "06-index",
            "kind": "index",
            "title": "Index",
            "start_page": 23,
            "end_page": 23,
            # Even if backmatter has folio "1" or "vii", frontmatter wins lowercase Roman and body wins Arabic!
            "printed_start_folio": "vii",
            "nodes": [
                {"kind": "page_anchor", "page_number": 23, "printed_folio": "1"},
                {"kind": "index_entry", "tagged_text": "Dutt, 1"},
            ],
            "footnotes": [],
        },
    ]
    targets = collect_toc_folio_targets(sections)
    p_fw = parse_printed_toc_line("FOREWORD . . . . . . . vii", targets)
    assert p_fw is not None and p_fw.target_slug == "02-foreword" and p_fw.target_page == 5
    assert p_fw.label_tagged == "FOREWORD" and p_fw.folio_display == "vii"

    p_ch1 = parse_printed_toc_line("I. <sc>The Dutt Family</sc> . . . 1", targets)
    assert p_ch1 is not None and p_ch1.target_slug == "04-ch1" and p_ch1.target_page == 11
    assert p_ch1.label_tagged == "I. <sc>The Dutt Family</sc>"

    p_rng = parse_printed_toc_line("Introduction .. ix—xii", targets)
    assert p_rng is not None and p_rng.target_slug == "03-intro" and p_rng.folio_display == "ix—xii"

    # Negative guards
    assert parse_printed_toc_line("Reflections on the Events of 1857", targets) is None
    assert parse_printed_toc_line("CHAPTER IV", targets) is None
    assert parse_printed_toc_line("<sc>Portrait</sc> . . . <i>Frontispiece</i>", targets) is None
    assert (
        parse_printed_toc_line(
            "Bábar’s invasion (1526), 1; banishment in 1857, 6; materials for reference, 6.",
            targets,
        )
        is None
    )

    row_html = render_printed_toc_html(
        "I. <sc>The Dutt Family</sc> . . . 1",
        inline_fn=render_tagged_to_html,
        folio_targets=targets,
        build_href=lambda slug, pnum: f"{slug}.html#page-{pnum}",
    )
    assert ". . ." not in row_html
    assert 'href="04-ch1.html#page-11">1</a>' in row_html

    typ_row = render_printed_toc_typst(
        "FOREWORD . . . . . . . vii",
        inline_fn=lambda s: s,
        esc_fn=lambda s: s,
        folio_targets=targets,
    )
    assert "link(<page-5>)[vii]" in typ_row

    # Full edition validation across EPUB, One-Page HTML, Web, and Hugo
    master = {
        "book_id": "toc-links-book",
        "collection": "general-heritage",
        "edition_tier": "machine_checked",
        "metadata": {"title": "TOC Links Test", "authors": ["Author"], "language": "en"},
        "quality_summary": {"readiness": {}},
        "sections": [{**s, "section_id": f"s{i}"} for i, s in enumerate(sections, 1)],
    }
    rd = build_reading_edition(master)
    ed_root = tmp_path / "toc_ed"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    (ed_root / "book_ast.json").write_text(json.dumps(master), encoding="utf-8")
    render_scholarly_markdown(master, ed_root / "markdown" / "toc-links-book.md")
    render_onepage_html(rd, ed_root / "html" / "toc-links-book.html")
    render_epub3(rd, ed_root / "epub" / "toc-links-book.epub")
    render_web_edition(rd, ed_root / "web", has_pdf=False, has_datasets=False, has_tei=False)
    render_hugo_edition(rd, ed_root / "web" / "hugo", edition_date="2026-12-02")

    op = (ed_root / "html" / "toc-links-book.html").read_text(encoding="utf-8")
    assert 'href="#page-5">vii</a>' in op and 'href="#page-11">1</a>' in op
    web_contents = (ed_root / "web" / "chapters" / "01-contents.html").read_text(encoding="utf-8")
    assert 'href="02-foreword.html#page-5">vii</a>' in web_contents
    assert "materials for reference, 6." in web_contents
    val = validate_compiled_edition(ed_root, check_datasets=False)
    assert val["ok"], val["errors"]


def test_reading_edition_toc_labels_heading_note_hoist_frontmatter_quotes_and_glossary(tmp_path: Path) -> None:
    # 1. split_display_title normalizes shouting structural labels while keeping Roman numerals intact
    assert split_display_title("CHAPTER III: THE MAURYAS") == ("Chapter III", "The Mauryas")
    assert split_display_title("BOOK II: DECCAN") == ("Book II", "Deccan")
    assert split_display_title("PART IV: TAXES") == ("Part IV", "Taxes")
    assert split_display_title("II.1. Brahman, or the Universal Soul") == ("II.1", "Brahman, or the Universal Soul")

    # 2. Repeated heading footnote hoisting (`lays-of-ancient-india` p. 64) + Frontmatter split + Quotes + Glossary
    long_prose = "This substantive prefatory notice explains the archival compilation of the volume in detail. " * 5
    oxford_multi = (
        "“We hold ourselves bound to the Natives of our Indian territories by the same obligations of duty "
        "which bind us to all our other subjects. [[FOLIO:10:2]] “And our subjects of whatever race or creed, "
        "be freely and impartially admitted to offices in our service.”"
    )
    running_margin_quote = (
        'The Select Committee stated "that "the officers of Govern- "ment are "never sincere in their '
        'intentions of per- "mission or unalter- "able rules, as it is con- "sidered fair- "minded for '
        'twenty- "one years; "and that circum- "ſtances of intellec- "tual progress cannot be de- "nied '
        'when Lord Monteagle com- "plained of it." "While it remains notorious, we keep gum-"lac," and '
        '"<i>Dastur-ul-\'amal</i>" intact.'
    )
    master = {
        "book_id": "reading-f34-f24-f25",
        "collection": "general-heritage",
        "edition_tier": "machine_checked",
        "metadata": {"title": "Lays & Glossaries", "authors": ["R. C. Dutt"], "language": "en"},
        "quality_summary": {"readiness": {}},
        "sections": [
            {
                "section_id": "s1",
                "slug": "01-frontmatter",
                "kind": "frontmatter",
                "title": "Frontmatter",
                "start_page": 1,
                "end_page": 1,
                "nodes": [
                    {"kind": "heading", "level": 1, "tagged_text": "LAYS OF ANCIENT INDIA"},
                    {"kind": "imprint", "tagged_text": "LONDON: 1894"},
                ],
                "footnotes": [],
            },
            {
                "section_id": "s2",
                "slug": "02-prefatory-frontmatter",
                "kind": "frontmatter",
                "title": "Frontmatter",
                "start_page": 2,
                "end_page": 2,
                "nodes": [{"kind": "paragraph", "tagged_text": long_prose}],
                "footnotes": [],
            },
            {
                "section_id": "s3",
                "slug": "21-brahman",
                "kind": "chapter",
                "title": "II.1. Brahman, or the Universal Soul",
                "start_page": 64,
                "end_page": 65,
                "nodes": [
                    {"kind": "page_anchor", "page_number": 64, "printed_folio": "52"},
                    {
                        "kind": "heading",
                        "level": 2,
                        "tagged_text": "<i>BRAHMAN,<sup>[[NOTE:sec-21-fn-001:1:*]]</sup> OR THE UNIVERSAL SOUL.</i>",
                    },
                    {"kind": "paragraph", "tagged_text": running_margin_quote},
                    {"kind": "blockquote", "tagged_text": oxford_multi},
                ],
                "footnotes": [
                    {
                        "note_id": "sec-21-fn-001",
                        "label": "*",
                        "page_number": 64,
                        "printed_folio": "52",
                        "tagged_text": "<i>Chhāndogya Upanishad</i>, iii. 14.",
                    }
                ],
            },
            {
                "section_id": "s4",
                "slug": "64-glossary",
                "kind": "backmatter",
                "title": "Glossary of Indian Terms",
                "start_page": 70,
                "end_page": 70,
                "nodes": [
                    {"kind": "paragraph", "tagged_text": "<sc>ADAWLUT</sc>.—A court of justice."},
                    {"kind": "list_item", "tagged_text": "<i>Āchārya</i>.—A spiritual preceptor."},
                ],
                "footnotes": [],
            },
        ],
    }

    rd = build_reading_edition(master)
    s_leaf, s_pref, s_brahman, s_gloss = rd["sections"]

    # Frontmatter title leaf vs substantive Prefatory Matter
    assert s_leaf["is_title_leaf_frontmatter"] is True
    assert s_leaf["display_title"] == "" and s_leaf["nav_title"] == "Original Title Leaf"
    assert not s_leaf["nodes"][0].get("opening")

    assert not s_pref.get("is_title_leaf_frontmatter")
    assert s_pref["slug"] == "02-prefatory-frontmatter"
    assert s_pref["display_title"] == "Prefatory Matter"

    # Heading footnote hoisted onto section title_tagged
    assert "[[NOTE:sec-21-fn-001:1:*]]" in s_brahman["title_tagged"]
    assert "[[NOTE:sec-21-fn-001:1:*]]" in s_brahman["title_note_markers"]

    # Quote healing checks
    healed_p = next(n["tagged_text"] for n in s_brahman["nodes"] if n["kind"] == "paragraph")
    for solid in (
        "Government",
        "permission",
        "unalterable",
        "considered",
        "circumſtances",
        "intellectual",
        "denied",
        "complained",
    ):
        assert solid in healed_p, f"Missing healed word {solid!r} in {healed_p!r}"
    assert "fair-minded" in healed_p and "twenty-one" in healed_p
    assert "stated “that the officers" in healed_p  # opening quote preserved, mid-sentence running `“` stripped!
    assert "“While it remains notorious" in healed_p  # post-period quote preserved!
    assert 'gum-"lac,"' in healed_p or "gum-”lac,”" in healed_p or "gum-“lac,”" in healed_p
    assert "Dastur-ul-’amal" in healed_p
    # Legitimate Oxford multi-paragraph quote (`open_q=2, close_q=1`) untouched!
    healed_ox = next(n["tagged_text"] for n in s_brahman["nodes"] if n["kind"] == "blockquote")
    assert healed_ox.count("“") == 2 and "[[FOLIO:10:2]] “And our subjects" in healed_ox

    # Glossary checks
    assert not s_gloss["nodes"][0].get("opening")
    assert all(n.get("glossary_entry") is True for n in s_gloss["nodes"])

    # End-to-end HTML, EPUB, Web, and Hugo validation (0 unlinked notes, 0 duplicate IDs, 0 broken links)
    ed_root = tmp_path / "f34_ed"
    ed_root.mkdir(parents=True, exist_ok=True)
    (ed_root / "EDITORIAL_NOTE.md").write_text("# Note\n", encoding="utf-8")
    (ed_root / "book_ast.json").write_text(json.dumps(master), encoding="utf-8")
    render_scholarly_markdown(master, ed_root / "markdown" / "reading-f34-f24-f25.md")
    render_onepage_html(rd, ed_root / "html" / "reading-f34-f24-f25.html")
    render_epub3(rd, ed_root / "epub" / "reading-f34-f24-f25.epub")
    render_web_edition(rd, ed_root / "web", has_pdf=False, has_datasets=False, has_tei=False)
    render_hugo_edition(rd, ed_root / "web" / "hugo", edition_date="2026-12-02")

    _, _, ch_xhtml = chapter_html(s_brahman, xhtml=True, figure_src=lambda _: None)
    assert ch_xhtml.count('class="nref"') == 1
    assert "BRAHMAN," not in ch_xhtml  # duplicate heading dropped in HTML/EPUB!

    web_brahman = (ed_root / "web" / "chapters" / "21-brahman.html").read_text(encoding="utf-8")
    assert web_brahman.count('role="doc-noteref"') == 1
    assert "BRAHMAN," not in web_brahman

    web_leaf = (ed_root / "web" / "chapters" / "01-frontmatter.html").read_text(encoding="utf-8")
    assert "frontmatter-monument" in web_leaf
    assert ">Frontmatter<" not in web_leaf

    val = validate_compiled_edition(ed_root, check_datasets=False)
    assert val["ok"], val["errors"]

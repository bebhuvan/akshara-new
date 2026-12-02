"""Zero-cost full-corpus archival evidence replay and anti-hack AST gate (DECISIONS.md D38).

Measures objective corpus-wide invariants across compiled `library/` editions, active `ir/blocks.json`
runs, and `src/akshara/` AST boundaries without touching Zone B extraction or provider modules.
"""

from __future__ import annotations

import ast
import csv
import html
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any

from akshara.core.config import BookConfig
from akshara.core.paths import RepoPaths
from akshara.ir.ast_shapes import classify_margin_note_role, iter_index_node_and_subentries
from akshara.ir.types import ReviewCategory
from akshara.proofing.corrections import load_book_corrections, prepare_post_correction_blocks
from akshara.size_budget import measure_source
from akshara.validation import assembly_integrity
from akshara.validation.compiled_edition import (
    _MD_LAZY_MARGIN_BLOCKQUOTE_RE,
    count_ast_escaped_pseudo_tags,
    count_ast_leaked_entities_and_pseudo_tags,
    count_ast_section_note_callouts,
    count_ast_thead_rowspan_overflows,
    count_false_unlinked_note_stamps,
    count_fragmented_index_blocks,
    count_html_heading_level_skips,
    count_typst_same_page_duplicate_footnotes,
    inspect_print_pdf_overlaps,
)

_ADJ_STYLE_TAG_RE = re.compile(r"</(i|b|sc)>\s*<\1>")
_ADJ_SAME_LINE_TAG_RE = re.compile(r"</(i|b|sc)>[ \t]*<\1>")
_INLINE_STYLE_TAG_RE = re.compile(r"<(/?)(i|b|sc)>")
_LEAKED_PLACEHOLDER_RE = re.compile(r"\[\[(?:NOTE|FOLIO):[^\]]+\]\]")
_AST_NOTE_ID_RE = re.compile(r"\[\[NOTE:([^:\]]+):")
_HUGO_FN_TARGET_RE = re.compile(r'data-fn-target="([^"]+)"')
_HUGO_FRONTMATTER_RE = re.compile(r"^---\r?\n[\s\S]*?\r?\n---\s*(?:\r?\n|$)")
_TEI_NS = "{http://www.tei-c.org/ns/1.0}"
_XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
_BOOK_SPECIFIC_COMPILER_RE = re.compile(
    r"asiatic society|peishwa|buchanan|naoroji|etheridge|banerji|foster|dutt|moreland|palas",
    re.IGNORECASE,
)

_LOWER_IS_BETTER_METRICS: tuple[str, ...] = (
    "page_accounting_mismatches",
    "fail_closed_pages",
    "hard_corruption_nodes",
    "adjacent_uncoalesced_style_tags",
    "unjudged_tables_marked_verified",
    "books_with_zero_total_tables_badged_arithmetic",
    "unlinked_ast_footnotes",
    "ast_leaked_html_entities_or_pseudo_tags",
    "multiline_style_spans_crossing_newline",
    "markdown_leaked_placeholder_tokens",
    "markdown_dropped_ast_note_callouts",
    "tei_divtop_or_schema_violations",
    "tei_dangling_internal_refs",
    "print_unlinked_endnotes",
    "manifests_leaking_local_home_path",
    "markdown_lazy_margin_blockquotes",
    "web_leaf_labeled_as_folio_kickers",
    "tidy_unparsed_raised_decimals",
    "swallowed_table_subheaders",
    "ast_thead_rowspan_overflows",
    "ast_spread_header_grid_overflows",
    "false_locus_margin_notes",
    "ast_escaped_control_sequences",
    "ast_content_blocks_missing",
    "ast_blocks_published_twice",
    "ast_figure_orientation_conflicts",
    "ast_heading_level_skips",
    "ast_prompt_text_leaks",
    "suspected_glued_words",
    "suspected_dead_body_callouts",
    "suspected_footnote_spills_into_body",
    "suspected_severed_paragraphs",
    "suspected_prose_below_footnotes",
    "suspected_page_turn_catchwords",
    "suspected_headless_dropcaps",
    "suspected_running_quote_tears",
    "ast_escaped_pseudo_tags",
    "ast_duplicate_adjacent_callouts",
    "typst_duplicate_same_page_footnotes",
    "typst_header_footnotes",
    "ineffective_applied_corrections",
    "false_unlinked_note_stamps",
    "ast_notes_starting_with_own_label",
    "fragmented_index_blocks",
    "post_reading_heading_skips",
    "suspected_paragraphs_split_by_table",
    "ir_transposed_upright_pages",
    "ast_plate_caption_overlaps",
    "print_pdf_table_overlap_pages",
    "print_pdf_text_overlap_pages",
    "print_pdf_offpage_pages",
    "hardcoded_book_id_count",
    "zone_a_provider_import_count",
    "book_specific_compiler_literal_count",
    "files_over_budget_count",
)
_NON_DECREASING_METRICS: tuple[str, ...] = (
    "compiled_books",
    "extracted_pages",
)


def _docstring_constant_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                ids.add(id(body[0].value))
    return ids


def _scan_architecture_anti_hack(repo: RepoPaths) -> dict[str, Any]:
    book_ids: list[str] = []
    if repo.books_dir.is_dir():
        book_ids = sorted(p.parent.name for p in repo.books_dir.glob("*/book.toml") if p.parent.name != "exam-v1")

    hardcoded_book_ids: list[dict[str, Any]] = []
    zone_a_provider_imports: list[dict[str, Any]] = []
    book_specific_compiler_literals: list[dict[str, Any]] = []

    src_pkg = repo.root / "src" / "akshara"
    if src_pkg.is_dir():
        for py in sorted(src_pkg.rglob("*.py")):
            rel = py.relative_to(repo.root).as_posix()
            try:
                tree = ast.parse(py.read_text(encoding="utf-8"), filename=rel)
            except SyntaxError:
                continue
            doc_ids = _docstring_constant_ids(tree)
            in_compiler = rel.startswith(("src/akshara/compiler/", "src/akshara/ir/"))
            in_zone_a = rel.startswith(
                (
                    "src/akshara/core/",
                    "src/akshara/ir/",
                    "src/akshara/source/",
                    "src/akshara/validation/",
                    "src/akshara/proofing/",
                    "src/akshara/compiler/",
                )
            )
            zone_b_prefixes = ("akshara.providers", "akshara.extraction")

            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_ids:
                    for bid in book_ids:
                        if bid in node.value:
                            hardcoded_book_ids.append({"file": rel, "line": node.lineno, "book_id": bid})
                    if in_compiler and len(node.value) <= 140 and _BOOK_SPECIFIC_COMPILER_RE.search(node.value):
                        book_specific_compiler_literals.append(
                            {"file": rel, "line": node.lineno, "literal": node.value}
                        )
                elif in_zone_a and isinstance(node, ast.ImportFrom) and node.module:
                    if node.module.startswith(zone_b_prefixes):
                        zone_a_provider_imports.append({"file": rel, "line": node.lineno, "module": node.module})
                elif in_zone_a and isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith(zone_b_prefixes):
                            zone_a_provider_imports.append({"file": rel, "line": node.lineno, "module": alias.name})

    src_dir = repo.root / "src"
    size_report = (
        measure_source(src_dir) if src_dir.is_dir() else {"python_files": 0, "total_lines": 0, "files_over_budget": {}}
    )
    return {
        "hardcoded_book_ids_in_src": hardcoded_book_ids,
        "zone_a_provider_imports": zone_a_provider_imports,
        "book_specific_compiler_literals": book_specific_compiler_literals,
        "size_budget": {
            "python_files": int(size_report["python_files"]),
            "total_lines": int(size_report["total_lines"]),
            "files_over_budget_count": len(size_report["files_over_budget"]),
        },
    }


def _has_hard_corruption(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            (code < 32 and ch not in "\n\r\t")
            or code == 127
            or 0x0080 <= code <= 0x009F
            or code == 0xFFFD
            or 0xE000 <= code <= 0xF8FF
            or 0xF0000 <= code <= 0x10FFFF
        ):
            return True
    return False


def _has_multiline_open_style(tagged_text: str) -> bool:
    if "\n" not in tagged_text:
        return False
    depth = {"i": 0, "b": 0, "sc": 0}
    for line in tagged_text.split("\n")[:-1]:
        for match in _INLINE_STYLE_TAG_RE.finditer(line):
            tag = match.group(2)
            depth[tag] = max(0, depth[tag] + (-1 if match.group(1) else 1))
        if any(val > 0 for val in depth.values()):
            return True
    return False


def _iter_section_content_nodes(sec: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = [x for n in sec.get("nodes") or [] for x in iter_index_node_and_subentries(n)]
    for fn in sec.get("footnotes") or []:
        nodes.extend(fn.get("nodes") or [])
    return nodes


def _empty_corpus_counts() -> dict[str, int]:
    return {
        "compiled_books": 0,
        "extracted_pages": 0,
        "blank_pages": 0,
        "fail_closed_pages": 0,
        "page_accounting_mismatches": 0,
        "raw_ir_blocks": 0,
        "hard_corruption_nodes": 0,
        "adjacent_uncoalesced_style_tags": 0,
        "ast_tables": 0,
        "ast_tables_with_total_row": 0,
        "manifest_tables": 0,
        "tables_marked_arithmetic_verified": 0,
        "unjudged_tables_marked_verified": 0,
        "books_with_zero_total_tables_badged_arithmetic": 0,
        "total_ast_footnotes": 0,
        "unlinked_ast_footnotes": 0,
        "ast_leaked_html_entities_or_pseudo_tags": 0,
        "multiline_style_spans_crossing_newline": 0,
        "markdown_leaked_placeholder_tokens": 0,
        "markdown_dropped_ast_note_callouts": 0,
        "tei_divtop_or_schema_violations": 0,
        "tei_dangling_internal_refs": 0,
        "print_unlinked_endnotes": 0,
        "manifests_leaking_local_home_path": 0,
        "markdown_lazy_margin_blockquotes": 0,
        "web_leaf_labeled_as_folio_kickers": 0,
        "tidy_unparsed_raised_decimals": 0,
        "swallowed_table_subheaders": 0,
        "ast_thead_rowspan_overflows": 0,
        "ast_spread_header_grid_overflows": 0,
        "false_locus_margin_notes": 0,
        "ast_escaped_control_sequences": 0,
        "ast_content_blocks_missing": 0,
        "ast_blocks_published_twice": 0,
        "ast_figure_orientation_conflicts": 0,
        "ast_heading_level_skips": 0,
        "ast_prompt_text_leaks": 0,
        "suspected_glued_words": 0,
        "suspected_dead_body_callouts": 0,
        "suspected_footnote_spills_into_body": 0,
        "suspected_severed_paragraphs": 0,
        "suspected_prose_below_footnotes": 0,
        "suspected_page_turn_catchwords": 0,
        "suspected_headless_dropcaps": 0,
        "suspected_running_quote_tears": 0,
        "ast_escaped_pseudo_tags": 0,
        "ast_duplicate_adjacent_callouts": 0,
        "typst_duplicate_same_page_footnotes": 0,
        "typst_header_footnotes": 0,
        "ineffective_applied_corrections": 0,
        "false_unlinked_note_stamps": 0,
        "ast_notes_starting_with_own_label": 0,
        "fragmented_index_blocks": 0,
        "post_reading_heading_skips": 0,
        "suspected_paragraphs_split_by_table": 0,
        "ir_transposed_upright_pages": 0,
        "ast_plate_caption_overlaps": 0,
        "print_pdf_table_overlap_pages": 0,
        "print_pdf_text_overlap_pages": 0,
        "print_pdf_offpage_pages": 0,
    }


def _replay_ast_and_print_surfaces(
    ast_doc: dict[str, Any],
    ed_dir: Path,
    prompt_phrases: set[str],
    counts: dict[str, int],
) -> None:
    counts["ast_leaked_html_entities_or_pseudo_tags"] += count_ast_leaked_entities_and_pseudo_tags(ast_doc)
    counts["ast_escaped_pseudo_tags"] += count_ast_escaped_pseudo_tags(ast_doc)
    counts["ast_duplicate_adjacent_callouts"] += len(assembly_integrity.find_duplicate_adjacent_callouts(ast_doc))
    counts["ast_thead_rowspan_overflows"] += count_ast_thead_rowspan_overflows(ast_doc)
    counts["ast_spread_header_grid_overflows"] += len(
        assembly_integrity.find_table_header_grid_overflows(ast_doc, spread_only=True)
    )
    counts["ast_escaped_control_sequences"] += assembly_integrity.count_escaped_control_sequences(ast_doc)
    counts["suspected_dead_body_callouts"] += len(assembly_integrity.find_bare_body_callouts(ast_doc))
    counts["ast_blocks_published_twice"] += len(assembly_integrity.find_blocks_published_twice(ast_doc))
    counts["ast_heading_level_skips"] += len(assembly_integrity.find_heading_level_skips(ast_doc))
    counts["ast_prompt_text_leaks"] += assembly_integrity.count_prompt_text_leaks(ast_doc, prompt_phrases)
    counts["suspected_glued_words"] += len(assembly_integrity.find_glued_words(ast_doc))
    counts["suspected_severed_paragraphs"] += len(assembly_integrity.find_severed_paragraphs(ast_doc))
    counts["suspected_headless_dropcaps"] += len(assembly_integrity.find_headless_dropcaps(ast_doc))
    counts["suspected_running_quote_tears"] += len(assembly_integrity.find_running_quote_tears(ast_doc))
    counts["ast_notes_starting_with_own_label"] += len(assembly_integrity.find_notes_starting_with_own_label(ast_doc))
    counts["suspected_paragraphs_split_by_table"] += len(assembly_integrity.find_paragraphs_split_by_table(ast_doc))
    counts["false_unlinked_note_stamps"] += count_false_unlinked_note_stamps(ast_doc, ed_dir)
    counts["fragmented_index_blocks"] += count_fragmented_index_blocks(ed_dir)
    counts["post_reading_heading_skips"] += count_html_heading_level_skips(ed_dir)
    print_dir = ed_dir / "print"
    if not print_dir.is_dir():
        return
    for typ_f in sorted(print_dir.glob("*.typ")):
        typ_txt = typ_f.read_text(encoding="utf-8")
        counts["typst_duplicate_same_page_footnotes"] += count_typst_same_page_duplicate_footnotes(typ_txt)
        counts["typst_header_footnotes"] += assembly_integrity.count_typst_header_footnotes(typ_txt)
    for pdf_f in sorted(print_dir.glob("*.pdf")):
        ov = inspect_print_pdf_overlaps(pdf_f)
        counts["print_pdf_table_overlap_pages"] += ov["table_overlap_pages"]
        counts["print_pdf_text_overlap_pages"] += ov["overlap_pages"]
        counts["print_pdf_offpage_pages"] += ov["offpage_pages"]


def _replay_active_run_ir(
    repo: RepoPaths,
    cfg: BookConfig,
    ast_doc: dict[str, Any],
    counts: dict[str, int],
) -> None:
    if not cfg.active_run_id:
        return
    run_dir = repo.run_dir(cfg.book_id, cfg.active_run_id, kind="canonical")
    ir_path = run_dir / "ir" / "blocks.json"
    if not ir_path.is_file():
        return
    ir_doc = json.loads(ir_path.read_text(encoding="utf-8"))
    pages = ir_doc.get("pages") or []
    for p_rec in pages:
        st = p_rec.get("status")
        if st == "extracted":
            counts["extracted_pages"] += 1
        elif st in {"blank", "blank_preflight"}:
            counts["blank_pages"] += 1
        elif st == "fail_closed":
            counts["fail_closed_pages"] += 1
    expected_pc = ir_doc.get("page_count")
    if not ir_doc.get("is_partial") and expected_pc and len(pages) != int(expected_pc):
        counts["page_accounting_mismatches"] += 1
    raw_blocks = ir_doc.get("blocks") or []
    counts["raw_ir_blocks"] += len(raw_blocks)
    book_corrs = load_book_corrections(cfg.book_id, paths=repo)
    corrected, _ = prepare_post_correction_blocks(
        raw_blocks,
        book_corrs,
        run_dir=run_dir,
        book_id=cfg.book_id,
        pages=pages,
        paths=repo,
    )
    counts["ineffective_applied_corrections"] += len(
        assembly_integrity.find_ineffective_applied_corrections(ast_doc, raw_blocks, corrected, book_corrs)
    )
    counts["ast_content_blocks_missing"] += len(
        assembly_integrity.find_content_blocks_missing_from_ast(ast_doc, corrected)
    )
    counts["suspected_footnote_spills_into_body"] += len(
        assembly_integrity.find_footnote_spills_into_body(ast_doc, corrected)
    )
    counts["suspected_prose_below_footnotes"] += len(
        assembly_integrity.find_prose_below_footnotes(corrected, ast_doc=ast_doc)
    )
    counts["suspected_page_turn_catchwords"] += len(assembly_integrity.find_page_turn_catchwords(corrected))
    counts["ast_figure_orientation_conflicts"] += len(
        assembly_integrity.find_figure_orientation_parity_conflicts(pages, corrected)
    )
    counts["ir_transposed_upright_pages"] += len(assembly_integrity.find_transposed_upright_pages(pages, corrected))
    counts["ast_plate_caption_overlaps"] += len(assembly_integrity.find_plate_caption_overlaps(ast_doc, corrected))


def _inspect_ast_table_node(
    node: dict[str, Any],
    tables_by_id: dict[str, bool],
    counts: dict[str, int],
) -> None:
    has_total = any(row.get("role") == "total" for row in (node.get("body_rows") or []))
    tid = str(node.get("table_id") or "")
    if tid:
        tables_by_id[tid] = has_total
    counts["ast_tables"] += 1
    if has_total:
        counts["ast_tables_with_total_row"] += 1
    for hr in (node.get("header_rows") or [])[1:]:
        if hr.get("role") != "subheader":
            continue
        rcells = hr.get("cells") or []
        ne_idxs = [ci for ci, c in enumerate(rcells) if str(c.get("plain_text") or "").strip()]
        if len(rcells) == 1 or (
            len(rcells) >= 3
            and all(int(c.get("colspan") or 1) == 1 for c in rcells)
            and ne_idxs
            and max(ne_idxs) <= 1
            and sum(1 for c in rcells[2:] if not str(c.get("plain_text") or "").strip()) >= 2
        ):
            counts["swallowed_table_subheaders"] += 1


def _inspect_ast_section_footnotes(sec: dict[str, Any], counts: dict[str, int]) -> None:
    for fn in sec.get("footnotes") or []:
        counts["total_ast_footnotes"] += 1
        if fn.get("is_unlinked"):
            counts["unlinked_ast_footnotes"] += 1
        fn_txt = str(fn.get("tagged_text") or "")
        if fn_txt:
            if _has_hard_corruption(fn_txt):
                counts["hard_corruption_nodes"] += 1
            counts["adjacent_uncoalesced_style_tags"] += len(_ADJ_STYLE_TAG_RE.findall(fn_txt))
        for mn in fn.get("margin_notes") or []:
            if mn.get("role") == "locus" and classify_margin_note_role(str(mn.get("plain_text") or "")) != "locus":
                counts["false_locus_margin_notes"] += 1
            mn_txt = str(mn.get("tagged_text") or "")
            if mn_txt:
                if _has_hard_corruption(mn_txt):
                    counts["hard_corruption_nodes"] += 1
                counts["adjacent_uncoalesced_style_tags"] += len(_ADJ_STYLE_TAG_RE.findall(mn_txt))


def _replay_ast_sections(ast_doc: dict[str, Any], counts: dict[str, int]) -> dict[str, bool]:
    tables_by_id: dict[str, bool] = {}
    for sec in ast_doc.get("sections") or []:
        for node in _iter_section_content_nodes(sec):
            kind = node.get("kind")
            if kind == "table":
                _inspect_ast_table_node(node, tables_by_id, counts)
            for mn in node.get("margin_notes") or []:
                if mn.get("role") == "locus" and classify_margin_note_role(str(mn.get("plain_text") or "")) != "locus":
                    counts["false_locus_margin_notes"] += 1
            for field in ("tagged_text", "caption_tagged", "plain_text"):
                val = str(node.get(field) or "")
                if val and _has_hard_corruption(val):
                    counts["hard_corruption_nodes"] += 1
                    break
            adj_re = _ADJ_SAME_LINE_TAG_RE if kind in {"verse", "epigraph", "index_entry"} else _ADJ_STYLE_TAG_RE
            for field in ("tagged_text", "caption_tagged"):
                val = str(node.get(field) or "")
                if val:
                    counts["adjacent_uncoalesced_style_tags"] += len(adj_re.findall(val))
            if kind in {"verse", "epigraph", "index_entry"} and _has_multiline_open_style(
                str(node.get("tagged_text") or "")
            ):
                counts["multiline_style_spans_crossing_newline"] += 1
        _inspect_ast_section_footnotes(sec, counts)
    return tables_by_id


def _replay_manifests_and_tidy(
    ed_dir: Path,
    tables_by_id: dict[str, bool],
    counts: dict[str, int],
) -> None:
    tm_path = ed_dir / "datasets" / "tables_manifest.json"
    if tm_path.is_file():
        tm_doc = json.loads(tm_path.read_text(encoding="utf-8"))
        for tbl in tm_doc.get("tables") or []:
            counts["manifest_tables"] += 1
            if tbl.get("arithmetic_verified"):
                counts["tables_marked_arithmetic_verified"] += 1
                if not tables_by_id.get(str(tbl.get("table_id") or ""), False):
                    counts["unjudged_tables_marked_verified"] += 1

    em_path = ed_dir / "edition_manifest.json"
    if em_path.is_file():
        em_raw = em_path.read_text(encoding="utf-8")
        if "/home/" in em_raw or "/Users/" in em_raw:
            counts["manifests_leaking_local_home_path"] += 1
        if '"tables:arithmetic"' in em_raw and tables_by_id and not any(tables_by_id.values()):
            counts["books_with_zero_total_tables_badged_arithmetic"] += 1

    tidy_dir = ed_dir / "datasets" / "tidy"
    if tidy_dir.is_dir():
        for tf in tidy_dir.glob("*.tidy.csv"):
            with tf.open("r", encoding="utf-8", newline="") as fh:
                for trow in csv.DictReader(fh):
                    if not trow.get("value_numeric") and re.fullmatch(
                        r"\s*[+\-–—−]?\s*\d[\d,]*\u00b7\d*\s*", trow.get("raw_text") or ""
                    ):
                        counts["tidy_unparsed_raised_decimals"] += 1


def _replay_markdown_web_and_onepage(
    ed_dir: Path,
    ast_note_counts: Counter[str],
    counts: dict[str, int],
) -> None:
    expected_note_occ = sum(ast_note_counts.values())
    md_dir = ed_dir / "markdown"
    if md_dir.is_dir():
        md_counts: Counter[str] = Counter()
        md_files = list(md_dir.glob("*.md"))
        for md_file in md_files:
            md_txt = md_file.read_text(encoding="utf-8")
            counts["markdown_leaked_placeholder_tokens"] += len(_LEAKED_PLACEHOLDER_RE.findall(md_txt))
            counts["markdown_lazy_margin_blockquotes"] += len(_MD_LAZY_MARGIN_BLOCKQUOTE_RE.findall(md_txt))
            md_counts.update(re.findall(r"\[\^([^\]]+)\]", re.sub(r"^\[\^[^\]]+\]:", "", md_txt, flags=re.M)))
        if md_files and ast_note_counts:
            counts["markdown_dropped_ast_note_callouts"] += sum(
                max(0, cnt - md_counts.get(nid, 0)) for nid, cnt in ast_note_counts.items()
            )

    web_ch_dir = ed_dir / "web" / "chapters"
    if web_ch_dir.is_dir():
        for wf in web_ch_dir.glob("*.html"):
            if re.search(r'<p\s+class="imprint-kicker">[^<]*·\s*FOLIOS\s+', wf.read_text(encoding="utf-8")):
                counts["web_leaf_labeled_as_folio_kickers"] += 1

    hugo_dir = ed_dir / "web" / "hugo"
    if hugo_dir.is_dir():
        chap_dir = hugo_dir / "chapters"
        hugo_files = (
            list(chap_dir.glob("*.md"))
            if chap_dir.is_dir()
            else [p for p in hugo_dir.glob("*.md") if p.name != "_index.md"]
        )
        hugo_counts: Counter[str] = Counter()
        for hf in hugo_files:
            h_txt = hf.read_text(encoding="utf-8")
            counts["markdown_leaked_placeholder_tokens"] += len(_LEAKED_PLACEHOLDER_RE.findall(h_txt))
            fm_m = _HUGO_FRONTMATTER_RE.match(h_txt)
            h_body = h_txt[fm_m.end() :] if fm_m else h_txt
            if 'data-fn-target="' in h_body or 'class="prose-unit"' in h_body or 'class="apparatus-zone"' in h_body:
                hugo_counts.update(html.unescape(x) for x in _HUGO_FN_TARGET_RE.findall(h_body))
            else:
                hugo_counts.update(re.findall(r"\[\^([^\]]+)\]", re.sub(r"^\[\^[^\]]+\]:", "", h_body, flags=re.M)))
        if hugo_files and ast_note_counts:
            counts["markdown_dropped_ast_note_callouts"] += sum(
                max(0, cnt - hugo_counts.get(nid, 0)) for nid, cnt in ast_note_counts.items()
            )

    # The one-page edition carries every note mark and a link back from each note (D61; the
    # metric keeps its old name so corpus snapshots stay comparable).
    op_dir = ed_dir / "html"
    if op_dir.is_dir():
        for op_file in op_dir.glob("*.html"):
            op_txt = op_file.read_text(encoding="utf-8")
            ref_cnt = op_txt.count('class="nref"')
            back_cnt = op_txt.count('role="doc-backlink"')
            counts["print_unlinked_endnotes"] += max(0, expected_note_occ - ref_cnt) + max(0, ref_cnt - back_cnt)


def _count_tei_div_violations(el: ET.Element) -> int:
    violations = 1 if el.attrib.get("type") == "apparatus" else 0
    seen_b = False
    seen_sd = False
    for ch in el:
        ct = ch.tag.replace(_TEI_NS, "")
        if ct == "pb":
            continue
        if ct in {"head", "epigraph"}:
            if seen_b or seen_sd:
                violations += 1
        elif ct == "div":
            seen_sd = True
        else:
            if seen_sd:
                violations += 1
            seen_b = True
    return violations


def _replay_tei_surface(ed_dir: Path, counts: dict[str, int]) -> None:
    tei_dir = ed_dir / "tei"
    if not tei_dir.is_dir():
        return
    for tei_file in tei_dir.glob("*.xml"):
        try:
            t_root = ET.parse(tei_file).getroot()
        except ET.ParseError:
            counts["tei_divtop_or_schema_violations"] += 1
            continue
        t_ids = {el.attrib[_XML_ID] for el in t_root.iter() if _XML_ID in el.attrib}
        for el in t_root.iter():
            for p_attr in ("target", "facs", "edRef"):
                for tok in el.attrib.get(p_attr, "").split():
                    if tok.startswith("#") and tok[1:] not in t_ids:
                        counts["tei_dangling_internal_refs"] += 1
            if el.tag == f"{_TEI_NS}div":
                counts["tei_divtop_or_schema_violations"] += _count_tei_div_violations(el)
            elif el.tag == f"{_TEI_NS}row" and el.attrib.get("role", "data") not in {"data", "label"}:
                counts["tei_divtop_or_schema_violations"] += 1


_CONFIRMED_TO_BASE_CATEGORY: dict[str, str] = {
    ReviewCategory.ORTHOGRAPHIC_COMPOSITOR_VARIANT: ReviewCategory.ORTHOGRAPHIC_DIACRITIC_DRIFT,
    ReviewCategory.TABLE_COMPOSITOR_ARITHMETIC_VARIANT: ReviewCategory.TABLE_TOTAL_MISMATCH,
    ReviewCategory.TABLE_BLIND_TOTAL_CONFIRMED: ReviewCategory.TABLE_BLIND_TOTAL_DISAGREEMENT,
    ReviewCategory.FOOTNOTE_COMPOSITOR_VARIANT: ReviewCategory.FOOTNOTE_MARKER_MISMATCH,
    ReviewCategory.SCRIPT_CHARACTER_CONFIRMED: ReviewCategory.SCRIPT_ANOMALY,
    ReviewCategory.TEXT_OMISSION_CONFIRMED: ReviewCategory.SUSPECTED_TEXT_OMISSION,
}
_DECLARED_DISCARD_REASONS: frozenset[str] = frozenset({"column_head", "printer_ornament", "repeated_table_header"})


def _infer_base_category_from_item(item: dict[str, Any]) -> str:
    cat = str(item.get("category") or item.get("code") or "").removesuffix("_human_verified")
    if cat == ReviewCategory.FOOTNOTE_COMPOSITOR_VARIANT:
        msg = str(item.get("message") or "")
        return ReviewCategory.UNLABELLED_FOOTNOTE if "no note_label" in msg else ReviewCategory.FOOTNOTE_MARKER_MISMATCH
    return _CONFIRMED_TO_BASE_CATEGORY.get(cat, cat)


def _record_book_heuristic_telemetry(
    repo: RepoPaths,
    cfg: BookConfig,
    ast_doc: dict[str, Any],
    cat_counts: Counter[str],
    fired_base_cats: set[str],
    discard_counts: Counter[str],
    wrap_basis_counts: Counter[str],
) -> None:
    for item in (ast_doc.get("quality_summary") or {}).get("review_items") or []:
        cat = str(item.get("category") or item.get("code") or "")
        if cat:
            cat_counts[cat] += 1
            fired_base_cats.add(_infer_base_category_from_item(item))
    for sec in ast_doc.get("sections") or []:
        for db in sec.get("discarded_blocks") or []:
            reason = str(db.get("reason") or "")
            if reason:
                discard_counts[reason] += 1
    run_id = str(ast_doc.get("run_id") or cfg.active_run_id or "")
    if run_id:
        lw_path = repo.run_dir(cfg.book_id, run_id, kind="canonical") / "ir" / "line_wraps.json"
        if lw_path.is_file():
            lw_doc = json.loads(lw_path.read_text(encoding="utf-8"))
            for site in lw_doc.get("sites") or []:
                basis = str(site.get("basis") or "")
                if basis:
                    wrap_basis_counts[basis] += 1


def _finalize_heuristic_telemetry(
    cat_counts: Counter[str],
    discard_counts: Counter[str],
    wrap_basis_counts: Counter[str],
    *,
    extra_fired_base_cats: set[str] | None = None,
) -> dict[str, Any]:
    fired_base_cats: set[str] = set(extra_fired_base_cats or ())
    for cat, count in cat_counts.items():
        if count <= 0 or cat == ReviewCategory.FOOTNOTE_COMPOSITOR_VARIANT:
            continue
        base = cat.removesuffix("_human_verified")
        fired_base_cats.add(_CONFIRMED_TO_BASE_CATEGORY.get(base, base))
    if cat_counts.get(ReviewCategory.FOOTNOTE_COMPOSITOR_VARIANT, 0) > 0 and not (
        fired_base_cats & {str(ReviewCategory.FOOTNOTE_MARKER_MISMATCH), str(ReviewCategory.UNLABELLED_FOOTNOTE)}
    ):
        fired_base_cats.add(str(ReviewCategory.FOOTNOTE_MARKER_MISMATCH))

    primary_validator_cats = {
        str(c)
        for c in ReviewCategory
        if str(c) not in _CONFIRMED_TO_BASE_CATEGORY and c != ReviewCategory.COMPILED_EDITION_DEFECT
    }
    return {
        "validator_category_counts": dict(sorted(cat_counts.items())),
        "discarded_block_reason_counts": dict(sorted(discard_counts.items())),
        "line_wrap_basis_counts": dict(sorted(wrap_basis_counts.items())),
        "zero_firing_validator_categories": sorted(primary_validator_cats - fired_base_cats),
        "zero_firing_discard_reasons": sorted(_DECLARED_DISCARD_REASONS - set(discard_counts)),
    }


def _replay_compiled_corpus(repo: RepoPaths) -> tuple[dict[str, int], dict[str, Any]]:
    counts = _empty_corpus_counts()
    cat_counts: Counter[str] = Counter()
    fired_base_cats: set[str] = set()
    discard_counts: Counter[str] = Counter()
    wrap_basis_counts: Counter[str] = Counter()
    if not repo.books_dir.is_dir():
        return counts, _finalize_heuristic_telemetry(cat_counts, discard_counts, wrap_basis_counts)
    prompt_phrases = assembly_integrity.load_prompt_phrases(repo.root / "prompts")

    for toml_path in sorted(repo.books_dir.glob("*/book.toml")):
        book_id = toml_path.parent.name
        if book_id == "exam-v1":
            continue
        cfg = BookConfig.load(book_id, paths=repo)
        ed_dir = repo.edition_dir(cfg.collection, cfg.book_id)
        ast_path = ed_dir / "book_ast.json"
        if not ast_path.is_file():
            continue

        counts["compiled_books"] += 1
        ast_doc = json.loads(ast_path.read_text(encoding="utf-8"))
        _record_book_heuristic_telemetry(
            repo, cfg, ast_doc, cat_counts, fired_base_cats, discard_counts, wrap_basis_counts
        )
        _replay_ast_and_print_surfaces(ast_doc, ed_dir, prompt_phrases, counts)
        _replay_active_run_ir(repo, cfg, ast_doc, counts)
        tables_by_id = _replay_ast_sections(ast_doc, counts)
        _replay_manifests_and_tidy(ed_dir, tables_by_id, counts)
        ast_note_counts = count_ast_section_note_callouts(ast_doc)
        _replay_markdown_web_and_onepage(ed_dir, ast_note_counts, counts)
        _replay_tei_surface(ed_dir, counts)

    return counts, _finalize_heuristic_telemetry(
        cat_counts, discard_counts, wrap_basis_counts, extra_fired_base_cats=fired_base_cats
    )


def evaluate_corpus_evidence(paths: RepoPaths | None = None, *, code_only: bool = False) -> dict[str, Any]:
    """Evaluate offline `$0.00` architectural anti-hack invariants and full-corpus `BookAST`/output quality."""
    repo = paths or RepoPaths.from_root()
    arch = _scan_architecture_anti_hack(repo)
    if code_only:
        corpus_counts: dict[str, int] = {}
        heuristic_telemetry: dict[str, Any] = {}
    else:
        corpus_counts, heuristic_telemetry = _replay_compiled_corpus(repo)

    metrics: dict[str, int] = {
        **corpus_counts,
        "hardcoded_book_id_count": len(arch["hardcoded_book_ids_in_src"]),
        "zone_a_provider_import_count": len(arch["zone_a_provider_imports"]),
        "book_specific_compiler_literal_count": len(arch["book_specific_compiler_literals"]),
        "files_over_budget_count": int(arch["size_budget"]["files_over_budget_count"]),
    }
    return {
        "version": "corpus-evidence-v1",
        "code_only": code_only,
        "metrics": metrics,
        "heuristic_telemetry": heuristic_telemetry,
        "architecture_anti_hack": arch,
    }


def diff_corpus_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare two `evaluate_corpus_evidence` snapshots; fail if any tracked metric regresses."""
    b_metrics = dict(before.get("metrics") or {})
    a_metrics = dict(after.get("metrics") or {})
    all_keys = sorted(set(b_metrics) | set(a_metrics))

    improved: dict[str, dict[str, int]] = {}
    regressed: dict[str, dict[str, int]] = {}
    changed: dict[str, dict[str, int]] = {}

    for key in all_keys:
        if key not in b_metrics or key not in a_metrics:
            continue
        b_val = int(b_metrics[key])
        a_val = int(a_metrics[key])
        if a_val == b_val:
            continue
        entry = {"before": b_val, "after": a_val, "delta": a_val - b_val}
        changed[key] = entry
        if key in _LOWER_IS_BETTER_METRICS:
            if a_val < b_val:
                improved[key] = entry
            else:
                regressed[key] = entry
        elif key in _NON_DECREASING_METRICS:
            if a_val > b_val:
                improved[key] = entry
            else:
                regressed[key] = entry

    return {
        "ok": len(regressed) == 0,
        "improved": improved,
        "regressed": regressed,
        "changed": changed,
    }

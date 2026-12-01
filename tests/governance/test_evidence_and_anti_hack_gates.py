from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from akshara.cli import main as cli_main
from akshara.core.paths import RepoPaths
from akshara.maintenance import build_catalog_status, query_books_catalog, run_repo_doctor
from akshara.qa.corpus_replay import diff_corpus_snapshots, evaluate_corpus_evidence
from akshara.validation.scripts_and_orthography import validate_scripts_and_orthography


def test_architecture_anti_hack_invariants() -> None:
    repo = RepoPaths.from_root()
    report = evaluate_corpus_evidence(repo, code_only=True)
    metrics = report["metrics"]
    assert metrics["hardcoded_book_id_count"] == 0, report["architecture_anti_hack"]["hardcoded_book_ids_in_src"]
    assert metrics["zone_a_provider_import_count"] == 0, report["architecture_anti_hack"]["zone_a_provider_imports"]
    assert metrics["book_specific_compiler_literal_count"] == 0, report["architecture_anti_hack"][
        "book_specific_compiler_literals"
    ]


def test_canonical_docs_reconciled_with_d36_d37_d38() -> None:
    root = RepoPaths.from_root().root
    decisions = (root / "DECISIONS.md").read_text(encoding="utf-8")
    arch = (root / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    rubric = (root / "docs" / "DIGITIZATION_RUBRIC.md").read_text(encoding="utf-8")
    manifesto = (root / "docs" / "MANIFESTO_AND_EVOLUTION.md").read_text(encoding="utf-8")
    agents = (root / "AGENTS.md").read_text(encoding="utf-8")

    assert "## D38 —" in decisions
    assert "D38" in agents
    assert "## 9. Overarching Engineering Philosophy" in arch
    assert "## Framework for Evidence-Based Evolution" in rubric

    stale_two_person_phrases = (
        "two distinct human proofreaders",
        "two distinct people (P1 != P2)",
        "verified by **two distinct people",
    )
    for doc_name, text in (
        ("docs/MANIFESTO_AND_EVOLUTION.md", manifesto),
        ("docs/ARCHITECTURE.md", arch),
        ("docs/DIGITIZATION_RUBRIC.md", rubric),
    ):
        for phrase in stale_two_person_phrases:
            assert phrase not in text, f"Stale D17 mandatory two-person wording {phrase!r} left in {doc_name}"


def test_empirical_latin_orthography_guard_catches_real_corruptions_without_false_positives() -> None:
    real_corruptions = (
        "Kashmģr",
        "taslĥm",
        "BŃdh-Gayā",
        "Rājyaŕrī",
        "Jayapālatạh",
        "Dᴇᴄᴇᴍʙᴇʀ",
        "Kashmħr",
        "Nġlgiris",
        "JAHĀNGĠRPUR",
        "Őaka",
    )
    for tok in real_corruptions:
        items = validate_scripts_and_orthography(
            [{"block_id": "p0001-b0001", "page_number": 1, "type": "body", "plain_text": tok}],
            declared_scripts=["Latin"],
        )
        assert any(it.category == "script_anomaly" for it in items), f"Failed to flag empirical slip {tok!r}"

    legit_historical_forms = (
        "Rájputána Śaṅkara ʿAin-i-Akbarī Sørensen Csoma de Kőrös François Bernier ꝑticular shew connexion"
    )
    legit_items = validate_scripts_and_orthography(
        [{"block_id": "p0002-b0001", "page_number": 2, "type": "body", "plain_text": legit_historical_forms}],
        declared_scripts=["Latin"],
    )
    assert legit_items == []


def test_corpus_evidence_scorecard_and_diff_on_synthetic_repo(tmp_path: Path) -> None:
    (tmp_path / "collections").mkdir()
    (tmp_path / "collections" / "indian-economic-history.toml").write_text(
        'slug = "indian-economic-history"\ntitle = "IEH"\n', encoding="utf-8"
    )
    bdir = tmp_path / "books" / "demo-book"
    bdir.mkdir(parents=True)
    (bdir / "book.toml").write_text(
        '[book]\nbook_id = "demo-book"\ntitle = "Demo"\nauthors = ["Author"]\ncollection = "indian-economic-history"\n',
        encoding="utf-8",
    )
    ed = tmp_path / "library" / "indian-economic-history" / "demo-book"
    (ed / "datasets").mkdir(parents=True)
    (ed / "markdown").mkdir(parents=True)

    ast_path = ed / "book_ast.json"
    ast_payload = {
        "sections": [
            {
                "nodes": [
                    {"kind": "verse", "tagged_text": "<sc>First line\nSecond line</sc>"},
                    {
                        "kind": "table",
                        "table_id": "tbl-001",
                        "body_rows": [{"role": "data", "cells": [{"text": "10"}]}],
                    },
                    {
                        "kind": "paragraph",
                        "tagged_text": "Clean diplomatic prose.",
                        "plain_text": "Clean diplomatic prose.",
                    },
                ],
                "footnotes": [],
            }
        ]
    }
    ast_path.write_text(json.dumps(ast_payload), encoding="utf-8")
    tm_path = ed / "datasets" / "tables_manifest.json"
    tm_path.write_text(json.dumps({"tables": [{"table_id": "tbl-001", "arithmetic_verified": True}]}), encoding="utf-8")
    em_path = ed / "edition_manifest.json"
    em_path.write_text(json.dumps({"source": "/home/alice/demo", "tags": ["tables:arithmetic"]}), encoding="utf-8")
    (ed / "markdown" / "01.md").write_text("Clean chapter.\n", encoding="utf-8")

    paths = RepoPaths.from_root(tmp_path)
    before = evaluate_corpus_evidence(paths)
    assert before["metrics"]["compiled_books"] == 1
    assert before["metrics"]["multiline_style_spans_crossing_newline"] == 1
    assert before["metrics"]["unjudged_tables_marked_verified"] == 1
    assert before["metrics"]["books_with_zero_total_tables_badged_arithmetic"] == 1
    assert before["metrics"]["manifests_leaking_local_home_path"] == 1

    # Fix all 4 defects cleanly
    ast_payload["sections"][0]["nodes"][0]["tagged_text"] = "<sc>First line</sc>\nSecond line"
    ast_path.write_text(json.dumps(ast_payload), encoding="utf-8")
    tm_path.write_text(
        json.dumps({"tables": [{"table_id": "tbl-001", "arithmetic_verified": False}]}), encoding="utf-8"
    )
    em_path.write_text(json.dumps({"source": "sources/demo.originals.pdf", "tags": []}), encoding="utf-8")

    after = evaluate_corpus_evidence(paths)
    improved_diff = diff_corpus_snapshots(before, after)
    assert improved_diff["ok"] is True
    for key in (
        "multiline_style_spans_crossing_newline",
        "unjudged_tables_marked_verified",
        "books_with_zero_total_tables_badged_arithmetic",
        "manifests_leaking_local_home_path",
    ):
        assert key in improved_diff["improved"]

    # Regression guard: introduce U+FFFD corruption
    ast_payload["sections"][0]["nodes"][2]["plain_text"] = "Broken \ufffd prose."
    ast_path.write_text(json.dumps(ast_payload), encoding="utf-8")
    corrupted = evaluate_corpus_evidence(paths)
    regressed_diff = diff_corpus_snapshots(after, corrupted)
    assert regressed_diff["ok"] is False
    assert "hard_corruption_nodes" in regressed_diff["regressed"]

    # Footnote-embedded D1 tables with a total row must be counted and accepted when arithmetic_verified=True
    ast_payload["sections"][0]["nodes"][2]["plain_text"] = "Clean diplomatic prose."
    ast_payload["sections"][0]["footnotes"] = [
        {
            "note_id": "sec-01-fn-001",
            "label": "1",
            "tagged_text": "Summary:",
            "is_unlinked": False,
            "nodes": [
                {
                    "kind": "table",
                    "table_id": "tbl-fn-001",
                    "body_rows": [
                        {"role": "data", "cells": [{"text": "10"}]},
                        {"role": "total", "cells": [{"text": "10"}]},
                    ],
                },
                {
                    "kind": "table",
                    "table_id": "tbl-fn-002",
                    "body_rows": [{"role": "data", "cells": [{"text": "5"}]}],
                },
            ],
        }
    ]
    ast_path.write_text(json.dumps(ast_payload), encoding="utf-8")
    tm_path.write_text(
        json.dumps(
            {
                "tables": [
                    {"table_id": "tbl-001", "arithmetic_verified": False},
                    {"table_id": "tbl-fn-001", "arithmetic_verified": True},
                    {"table_id": "tbl-fn-002", "arithmetic_verified": True},
                ]
            }
        ),
        encoding="utf-8",
    )
    fn_tbl_report = evaluate_corpus_evidence(paths)
    assert fn_tbl_report["metrics"]["ast_tables"] == 3
    assert fn_tbl_report["metrics"]["ast_tables_with_total_row"] == 1
    assert fn_tbl_report["metrics"]["unjudged_tables_marked_verified"] == 1
    tm_path.write_text(
        json.dumps(
            {
                "tables": [
                    {"table_id": "tbl-001", "arithmetic_verified": False},
                    {"table_id": "tbl-fn-001", "arithmetic_verified": True},
                    {"table_id": "tbl-fn-002", "arithmetic_verified": False},
                ]
            }
        ),
        encoding="utf-8",
    )
    fn_tbl_clean = evaluate_corpus_evidence(paths)
    assert fn_tbl_clean["metrics"]["unjudged_tables_marked_verified"] == 0


def test_clean_repository_test_and_package_topology() -> None:
    root = RepoPaths.from_root().root
    assert list((root / "tests").glob("test_*.py")) == [], "Loose test_*.py files belong in tests/<domain>/"
    test_domains = {d.name for d in (root / "tests").iterdir() if d.is_dir() and not d.name.startswith("__")}
    assert test_domains == {"core", "source", "extraction", "validation", "compiler", "proofing", "governance"}

    forbidden_dump_names = re.compile(r"(wave\d|stage\d|_audit_|_upgrades|pre_flight|preflight|temp|misc)", re.I)
    bad_names = [
        p.relative_to(root).as_posix() for p in (root / "tests").rglob("*.py") if forbidden_dump_names.search(p.name)
    ]
    assert bad_names == [], f"Chronological/grab-bag test filenames forbidden: {bad_names}"

    top_src = {p.name for p in (root / "src" / "akshara").glob("*.py")}
    assert top_src <= {"__init__.py", "cli.py", "maintenance.py", "rubric.py", "size_budget.py"}
    src_pkgs = {d.name for d in (root / "src" / "akshara").iterdir() if d.is_dir() and not d.name.startswith("__")}
    assert src_pkgs == {"core", "ir", "source", "providers", "extraction", "validation", "compiler", "proofing", "qa"}
    assert json.loads((root / "config" / "size_ratchet.json").read_text(encoding="utf-8")) == {}
    verify_script = (root / "verify").read_text(encoding="utf-8")
    assert "size-budget --fail" in verify_script
    assert "ty check" in verify_script

    assert {p.name for p in root.glob("*.md")} == {"README.md", "AGENTS.md", "DECISIONS.md", "CATALOG_STATUS.md"}
    assert len(list((root / "docs").glob("*.md"))) == 7
    assert [d for d in (root / "docs").iterdir() if d.is_dir()] == []
    assert len(list((root / "reviews").glob("*.md"))) <= 5
    assert list((root / "src").rglob("*.md")) == []
    assert list((root / "tests").rglob("*.md")) == []

    assert "## D39 —" in (root / "DECISIONS.md").read_text(encoding="utf-8")
    assert "## 10. Philosophy of Documentation & Clean Repository Topology" in (
        root / "docs" / "ARCHITECTURE.md"
    ).read_text(encoding="utf-8")


def test_books_discovery_query_cli_and_doctor_sprawl_guards(tmp_path: Path, capsys) -> None:
    (tmp_path / "collections").mkdir()
    (tmp_path / "collections" / "indian-economic-history.toml").write_text(
        'slug = "indian-economic-history"\ntitle = "Indian Economic History"\n', encoding="utf-8"
    )
    akbar_dir = tmp_path / "books" / "india-akbar"
    akbar_dir.mkdir(parents=True)
    (akbar_dir / "book.toml").write_text(
        '[book]\nbook_id = "india-akbar"\ntitle = "India at the Death of Akbar"\n'
        'authors = ["W. H. Moreland"]\npublication_year = 1920\ncollection = "indian-economic-history"\n',
        encoding="utf-8",
    )
    (akbar_dir / "dossier.md").write_text("# Akbar Dossier\n", encoding="utf-8")

    watt_dir = tmp_path / "books" / "queued-watt"
    watt_dir.mkdir(parents=True)
    (watt_dir / "book.toml").write_text(
        '[book]\nbook_id = "queued-watt"\ntitle = "The Commercial Products of India"\n'
        'authors = ["George Watt"]\npublication_year = 1908\ncollection = "indian-economic-history"\n',
        encoding="utf-8",
    )

    ed = tmp_path / "library" / "indian-economic-history" / "india-akbar"
    for sub in ("web", "epub", "markdown", "tei"):
        (ed / sub).mkdir(parents=True)
    (ed / "book_ast.json").write_text('{"sections": []}', encoding="utf-8")
    (ed / "web" / "index.html").write_text("<html></html>", encoding="utf-8")
    (ed / "epub" / "india-akbar.epub").write_text("epub", encoding="utf-8")
    (ed / "markdown" / "01.md").write_text("# Ch 1\n", encoding="utf-8")
    (ed / "tei" / "india-akbar.tei.xml").write_text("<TEI/>", encoding="utf-8")

    paths = RepoPaths.from_root(tmp_path)

    compiled_only = query_books_catalog(paths)
    assert compiled_only["match_count"] == 1
    assert compiled_only["books"][0]["book_id"] == "india-akbar"
    assert compiled_only["books"][0]["paths"]["web"] == "library/indian-economic-history/india-akbar/web/index.html"
    assert (
        compiled_only["books"][0]["paths"]["tei"]
        == "library/indian-economic-history/india-akbar/tei/india-akbar.tei.xml"
    )

    assert [b["book_id"] for b in query_books_catalog(paths, mode="queued")["books"]] == ["queued-watt"]
    assert query_books_catalog(paths, query="moreland 1920")["match_count"] == 1
    assert query_books_catalog(paths, query="watt")["match_count"] == 0
    assert query_books_catalog(paths, query="watt", mode="queued")["match_count"] == 1

    assert cli_main(["--root", str(tmp_path), "books", "moreland"]) == 0
    out = capsys.readouterr().out
    assert "india-akbar" in out
    assert "web: library/indian-economic-history/india-akbar/web/index.html" in out

    status_doc = build_catalog_status(paths=paths, write_markdown=True)
    assert status_doc["books"][0]["book_id"] == "india-akbar"
    catalog_md = (tmp_path / "CATALOG_STATUS.md").read_text(encoding="utf-8")
    assert "## 2. Digitized & Compiled Editions (1 Books)" in catalog_md
    assert "## 3. Queued & Benchmark Registry (1 Uncompiled)" in catalog_md
    assert "[Web](library/indian-economic-history/india-akbar/web/index.html)" in catalog_md
    assert "[EPUB](library/indian-economic-history/india-akbar/epub/india-akbar.epub)" in catalog_md

    # Tighten doctor sprawl guards: reviews cap (>5), docs subdir, and code .md files
    (tmp_path / "reviews").mkdir()
    for i in range(6):
        (tmp_path / "reviews" / f"brief-{i}.md").write_text("# Brief\n", encoding="utf-8")
    (tmp_path / "docs" / "notes").mkdir(parents=True)
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "README.md").write_text("# Stray\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "NOTES.md").write_text("# Stray\n", encoding="utf-8")

    doc_report = run_repo_doctor(paths=paths)
    msgs = "\n".join(i["message"] for i in doc_report["issues"] if i["check"] == "doc_sprawl")
    assert "Active `reviews/` brief cap exceeded" in msgs
    assert "Unexpected subdirectories in `docs/`" in msgs
    assert "`src/`" in msgs
    assert "`tests/`" in msgs


def test_zero_cross_renderer_coupling() -> None:
    """Leaf format renderers (`compiler/render_*.py`) must never import one another."""
    root = RepoPaths.from_root().root
    compiler_dir = root / "src" / "akshara" / "compiler"
    violations: list[str] = []
    for py in sorted(compiler_dir.glob("render_*.py")):
        own_mod = f"akshara.compiler.{py.stem}"
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                targets = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level == 1 and node.module is None:
                    targets = [f"akshara.compiler.{a.name}" for a in node.names]
                elif node.level == 1 and node.module:
                    targets = [f"akshara.compiler.{node.module}"]
                elif node.level == 0 and node.module:
                    targets = [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
                else:
                    continue
            else:
                continue
            for target in targets:
                if target.startswith("akshara.compiler.render_") and target != own_mod:
                    violations.append(f"{py.name}:{node.lineno} imports sibling renderer {target}")
    assert violations == [], f"Cross-renderer imports forbidden: {violations}"


def _discover_akshara_modules(src: Path) -> dict[str, tuple[Path, str]]:
    modules: dict[str, tuple[Path, str]] = {}
    for py in sorted(src.rglob("*.py")):
        rel = py.relative_to(src)
        parts = list(rel.with_suffix("").parts)
        if parts == ["__init__"]:
            mod, pkg = "akshara", "root"
        elif parts[-1] == "__init__":
            mod, pkg = "akshara." + ".".join(parts[:-1]), parts[0]
        else:
            mod, pkg = "akshara." + ".".join(parts), parts[0]
        modules[mod] = (py, pkg)
    return modules


def _resolve_akshara_target(name: str, modules: dict[str, tuple[Path, str]]) -> str | None:
    cur = name
    while cur:
        if cur in modules:
            return cur
        if "." not in cur:
            return None
        cur = cur.rsplit(".", 1)[0]
    return None


def _extract_akshara_import_candidates(
    node: ast.AST,
    rel_py: Path,
    pkg_violations: list[str],
) -> list[str]:
    if isinstance(node, ast.Import):
        return [a.name for a in node.names if a.name.startswith("akshara")]
    if isinstance(node, ast.ImportFrom):
        if (node.level or 0) > 0:
            pkg_violations.append(f"{rel_py}:{node.lineno} uses relative import")
            return []
        if node.module and node.module.startswith("akshara"):
            return [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
    return []


def _find_multi_node_sccs(adj: dict[str, set[str]]) -> list[list[str]]:
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[list[str]] = []

    def _strongconnect(v: str) -> None:
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)
        for w in sorted(adj[v]):
            if w not in indices:
                _strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            scc: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                scc.append(w)
                if w == v:
                    break
            if len(scc) > 1:
                sccs.append(sorted(scc))

    for m in sorted(adj):
        if m not in indices:
            _strongconnect(m)
    return sccs


def test_complete_acyclic_import_dag() -> None:
    """Enforce zero module-level SCC cycles, strict package rank DAG, and Zone A isolation (D38)."""
    src = RepoPaths.from_root().root / "src" / "akshara"
    ranks = {
        "size_budget": 0,
        "core": 1,
        "ir": 2,
        "source": 3,
        "providers": 3,
        "validation": 4,
        "rubric": 5,
        "proofing": 6,
        "compiler": 7,
        "extraction": 8,
        "qa": 9,
        "maintenance": 10,
        "cli": 11,
        "root": 12,
    }
    zone_a = {
        "size_budget",
        "core",
        "ir",
        "source",
        "validation",
        "rubric",
        "proofing",
        "compiler",
        "maintenance",
        "root",
    }

    modules = _discover_akshara_modules(src)
    adj: dict[str, set[str]] = {m: set() for m in modules}
    pkg_violations: list[str] = []
    zone_a_violations: list[str] = []

    for mod, (py, pkg) in modules.items():
        assert pkg in ranks, f"Unranked package/module {pkg!r} for {py}"
        rel_py = py.relative_to(src)
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for cand in _extract_akshara_import_candidates(node, rel_py, pkg_violations):
                tmod = _resolve_akshara_target(cand, modules)
                if not tmod or tmod in {mod, "akshara"}:
                    continue
                adj[mod].add(tmod)
                _, tpkg = modules[tmod]
                if pkg != tpkg:
                    if pkg in zone_a and tpkg not in zone_a:
                        zone_a_violations.append(f"{rel_py}:{node.lineno} Zone A {pkg} imports non-Zone-A {tmod}")
                    if ranks[pkg] <= ranks[tpkg]:
                        pkg_violations.append(
                            f"{rel_py}:{node.lineno} {pkg}(r={ranks[pkg]}) -> {tpkg}(r={ranks[tpkg]}) via {tmod}"
                        )

    sccs = _find_multi_node_sccs(adj)

    assert zone_a_violations == [], f"Zone A isolation violations: {zone_a_violations}"
    assert pkg_violations == [], f"Package rank DAG violations: {pkg_violations}"
    assert sccs == [], f"Module import cycles detected: {sccs}"


def _is_dataclass_decorator(dec: ast.expr) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    return (isinstance(target, ast.Name) and target.id == "dataclass") or (
        isinstance(target, ast.Attribute) and target.attr == "dataclass"
    )


def _has_slots_true(dec: ast.expr) -> bool:
    if not isinstance(dec, ast.Call):
        return False
    return any(
        kw.arg == "slots" and isinstance(kw.value, ast.Constant) and kw.value.value is True for kw in dec.keywords
    )


def test_all_dataclasses_use_slots() -> None:
    """Enforce `slots=True` on every `@dataclass` in `src/akshara/` and `ty check` in `./verify`."""
    root = RepoPaths.from_root().root
    assert "ty check" in (root / "verify").read_text(encoding="utf-8")

    src = root / "src" / "akshara"
    missing_slots: list[str] = []
    dataclass_count = 0
    for py in sorted(src.rglob("*.py")):
        rel = py.relative_to(src)
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for dec in node.decorator_list:
                if _is_dataclass_decorator(dec):
                    dataclass_count += 1
                    if not _has_slots_true(dec):
                        missing_slots.append(f"{rel}:{node.lineno} {node.name}")
    assert dataclass_count > 0
    assert missing_slots == [], f"Dataclasses missing slots=True: {missing_slots}"


def test_sibling_repo_public_api_contracts() -> None:
    """Guard public entrypoints imported by `akshara_proofing`, `akshara_site_v2`, and `build_gold.py`."""
    import importlib

    contracts = [
        ("akshara.core.paths", "RepoPaths"),
        ("akshara.maintenance", "build_catalog_status"),
        ("akshara.proofing", "load_book_corrections"),
        ("akshara.proofing", "prepare_post_correction_blocks"),
        ("akshara.proofing.corrections", "compute_page_text_sha256"),
        ("akshara.proofing.human_pages", "load_human_pages"),
        ("akshara.proofing.proofing_shards", "export_proofing_shards"),
        ("akshara.compiler.covers", "generate_cover_assets"),
        ("akshara.compiler.reading_edition", "build_reading_edition"),
        ("akshara.compiler.render_hugo", "dump_hugo_frontmatter_md"),
        ("akshara.compiler.render_hugo", "scrub_local_paths"),
    ]
    for mod_name, attr in contracts:
        mod = importlib.import_module(mod_name)
        assert callable(getattr(mod, attr, None)), f"Broken sibling-repo contract: {mod_name}.{attr}"


def _check_zone_a_clock_and_env_node(node: ast.AST, rel: Path, is_shell: bool, violations: list[str]) -> None:
    if is_shell:
        return
    if isinstance(node, ast.ImportFrom) and node.module == "os":
        for alias in node.names:
            if alias.name in {"environ", "getenv"}:
                violations.append(f"{rel}:{node.lineno} imports os.{alias.name}")
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr in {"now", "today", "utcnow", "fromtimestamp"}:
            violations.append(f"{rel}:{node.lineno} calls wall-clock .{node.func.attr}()")
        if node.func.attr == "time" and isinstance(node.func.value, ast.Name) and node.func.value.id == "time":
            violations.append(f"{rel}:{node.lineno} calls time.time()")
        if node.func.attr == "getenv":
            violations.append(f"{rel}:{node.lineno} calls os.getenv()")
    elif isinstance(node, ast.Attribute) and node.attr == "environ":
        violations.append(f"{rel}:{node.lineno} reads os.environ")


def test_functional_core_zero_io_and_clock() -> None:
    """Enforce zero disk/PDF/image I/O in pure IR/validator/compiler passes and zero clock/env outside library_staging."""
    src = RepoPaths.from_root().root / "src" / "akshara"
    pure_files = [
        *sorted((src / "ir").glob("*.py")),
        src / "validation" / "__init__.py",
        src / "validation" / "apparatus_and_integrity.py",
        src / "validation" / "colonial_numbers.py",
        src / "validation" / "rare_characters.py",
        src / "validation" / "scripts_and_orthography.py",
        src / "validation" / "tables.py",
        src / "compiler" / "ast_note_linking.py",
        src / "compiler" / "ast_tables.py",
        src / "compiler" / "endnote_links.py",
        src / "compiler" / "figure_orientation.py",
        src / "compiler" / "footnote_containers.py",
        src / "compiler" / "heading_levels.py",
        src / "compiler" / "hugo_frontmatter.py",
        src / "compiler" / "index_links.py",
        src / "compiler" / "index_tree.py",
        src / "compiler" / "inline_markers.py",
        src / "compiler" / "margin_notes.py",
        src / "compiler" / "page_furniture.py",
        src / "compiler" / "portal_assets.py",
        src / "compiler" / "portal_views.py",
        src / "compiler" / "prose_seams.py",
        src / "compiler" / "reading_edition.py",
        src / "compiler" / "reading_html.py",
        src / "compiler" / "section_assembler.py",
        src / "compiler" / "section_notes.py",
        src / "compiler" / "section_slicing.py",
        src / "compiler" / "spread_gutter.py",
        src / "compiler" / "spread_tables.py",
        src / "compiler" / "taxonomy.py",
        src / "compiler" / "toc_anchoring.py",
        src / "compiler" / "typst_template.py",
        src / "compiler" / "web_helpers.py",
    ]
    io_attrs = {
        "open",
        "exists",
        "read_text",
        "read_bytes",
        "write_text",
        "write_bytes",
        "is_file",
        "is_dir",
        "glob",
        "rglob",
        "mkdir",
        "iterdir",
        "unlink",
        "stat",
    }
    banned_imports = {"pymupdf", "fitz", "PIL", "subprocess", "requests", "fcntl", "shutil", "zipfile"}
    violations: list[str] = []

    for py in pure_files:
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        rel = py.relative_to(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.split(".")[0] in banned_imports or a.name == "akshara.core.atomic":
                        violations.append(f"{rel}:{node.lineno} imports {a.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in banned_imports or node.module == "akshara.core.atomic":
                    violations.append(f"{rel}:{node.lineno} imports {node.module}")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "open":
                    violations.append(f"{rel}:{node.lineno} calls open()")
                elif isinstance(node.func, ast.Attribute) and node.func.attr in io_attrs:
                    violations.append(f"{rel}:{node.lineno} calls .{node.func.attr}()")

    for pkg in ("ir", "validation", "compiler"):
        for py in sorted((src / pkg).glob("*.py")):
            rel = py.relative_to(src)
            is_shell = py.name == "library_staging.py"
            tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            for node in ast.walk(tree):
                _check_zone_a_clock_and_env_node(node, rel, is_shell, violations)

    assert violations == [], f"Functional core purity violations: {violations}"


def _collect_undeclared_category_emitters(src: Path, valid_categories: set[str]) -> list[str]:
    undeclared: list[str] = []
    for py in sorted(src.rglob("*.py")):
        rel = py.relative_to(src)
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "ReviewItem":
                if (
                    len(node.args) >= 3
                    and isinstance(node.args[2], ast.Constant)
                    and isinstance(node.args[2].value, str)
                    and node.args[2].value not in valid_categories
                ):
                    undeclared.append(f"{rel}:{node.lineno} {node.args[2].value!r}")
                for kw in node.keywords:
                    if (
                        kw.arg == "category"
                        and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str)
                        and kw.value.value not in valid_categories
                    ):
                        undeclared.append(f"{rel}:{node.lineno} {kw.value.value!r}")
            elif isinstance(node, ast.Dict) and py.name == "library_staging.py":
                for k, v in zip(node.keys, node.values, strict=True):
                    if (
                        isinstance(k, ast.Constant)
                        and k.value == "category"
                        and isinstance(v, ast.Constant)
                        and isinstance(v.value, str)
                        and v.value not in valid_categories
                    ):
                        undeclared.append(f"{rel}:{node.lineno} {v.value!r}")
    return undeclared


def test_review_category_exhaustiveness_and_routing(tmp_path: Path) -> None:
    """Enforce closed `ReviewCategory` vocabulary across emitters, taxonomy, reports, passport, and staging."""
    from akshara.compiler.library_staging import _resolve_edition_date
    from akshara.compiler.reports import (
        _EDITORIAL_HUMAN_LABELS,
        _MISSION_APPARATUS_CATEGORIES,
        _MISSION_TABLE_CATEGORIES,
        _partition_missions_and_sections,
    )
    from akshara.compiler.taxonomy import _TABLE_CONFIRMED_CATEGORIES, _TABLE_OPEN_FLAG_CATEGORIES
    from akshara.ir.types import ReviewCategory
    from akshara.ir.wire_text import CONTROL_CHARS_WARNING
    from akshara.proofing.passport import _CAT_W
    from akshara.validation import SCAN_CONFIRMED_UPGRADES

    valid_categories = {str(c) for c in ReviewCategory}
    assert CONTROL_CHARS_WARNING in valid_categories
    assert set(_TABLE_OPEN_FLAG_CATEGORIES) <= valid_categories
    assert set(_TABLE_CONFIRMED_CATEGORIES) <= valid_categories
    assert set(_MISSION_TABLE_CATEGORIES) <= valid_categories
    assert set(_MISSION_APPARATUS_CATEGORIES) <= valid_categories
    assert set(_EDITORIAL_HUMAN_LABELS) <= valid_categories
    assert set(_CAT_W) <= valid_categories
    assert set(SCAN_CONFIRMED_UPGRADES) <= valid_categories
    assert {target for target, _ in SCAN_CONFIRMED_UPGRADES.values()} <= valid_categories
    assert "table_collapsed_rows" in _TABLE_OPEN_FLAG_CATEGORIES
    assert "table_collapsed_rows" in _MISSION_TABLE_CATEGORIES
    assert "table_collapsed_rows" in _EDITORIAL_HUMAN_LABELS

    src = RepoPaths.from_root().root / "src" / "akshara"
    undeclared_emitters = _collect_undeclared_category_emitters(src, valid_categories)
    assert undeclared_emitters == [], f"Undeclared ReviewItem categories: {undeclared_emitters}"

    m_tables, m_app, m_ortho, _ = _partition_missions_and_sections(
        [{"page_number": 5, "block_id": "p0005-b0002", "severity": "review", "category": "table_collapsed_rows"}],
        [],
        {},
        [5],
    )
    assert len(m_tables) == 1 and m_tables[0]["code"] == "table_collapsed_rows"
    assert m_app == [] and m_ortho == []

    # Guard `_resolve_edition_date`: never emits 1970-01-01; ignores 1970-01-01 and reads run_summary.json
    ed_root = tmp_path / "edition"
    (ed_root / "web" / "hugo").mkdir(parents=True)
    (ed_root / "web" / "hugo" / "_index.md").write_text('---\ndate: "1970-01-01"\n---\n', encoding="utf-8")
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "run_summary.json").write_text('{"completed_at": "2026-11-27T10:00:00+00:00"}', encoding="utf-8")
    assert _resolve_edition_date(ed_root, run_dir, {"run_id": "g38-batch-v1"}) == "2026-11-27"
    (ed_root / "web" / "hugo" / "_index.md").write_text('---\ndate: "2026-11-26"\n---\n', encoding="utf-8")
    assert _resolve_edition_date(ed_root, run_dir, {"run_id": "g38-batch-v1"}) == "2026-11-26"


def test_heuristic_telemetry_contract() -> None:
    """Verify zero-firing heuristic telemetry maps scan-confirmed and human-verified upgrades back to base rules."""
    from collections import Counter

    from akshara.qa.corpus_replay import _finalize_heuristic_telemetry, _infer_base_category_from_item

    assert (
        _infer_base_category_from_item(
            {"category": "footnote_compositor_variant", "message": "Footnote has no note_label and is not marked"}
        )
        == "unlabelled_footnote"
    )
    assert (
        _infer_base_category_from_item(
            {"category": "footnote_compositor_variant", "message": "Callout * has no matching footnote"}
        )
        == "footnote_marker_mismatch"
    )

    telemetry = _finalize_heuristic_telemetry(
        Counter({"table_compositor_arithmetic_variant": 3, "rare_character_human_verified": 2}),
        Counter({"repeated_table_header": 4}),
        Counter({"corpus_attested": 10}),
        extra_fired_base_cats={"unlabelled_footnote"},
    )
    assert "table_total_mismatch" not in telemetry["zero_firing_validator_categories"]
    assert "rare_character" not in telemetry["zero_firing_validator_categories"]
    assert "unlabelled_footnote" not in telemetry["zero_firing_validator_categories"]
    assert "footnote_marker_mismatch" in telemetry["zero_firing_validator_categories"]
    assert "script_garble" in telemetry["zero_firing_validator_categories"]
    assert telemetry["zero_firing_discard_reasons"] == ["column_head", "printer_ornament"]

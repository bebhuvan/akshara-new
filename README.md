# Akshara (`akshara_new`)

**An archival digitization compiler and progressive proofreading platform for India's public-domain intellectual and economic heritage.**

Built for a solo-and-AI operator exploiting frontier vision-language models (readers `gemini-3.8-flash` and `gemini-4-hydrogen`, chosen per book and tested on a canary; `gemini-4-neon` complex rescue (`D36`); Gemini Batch API and Explicit Context Caching) alongside deterministic validation, unified multi-format rendering, and static zero-ops Distributed Proofreaders (`P1 -> P2`) community proofreading.

```text
Scans & JP2 Originals -> Lean Wire Observations -> Typed BlockIR -> Deterministic Validators
                      -> Unified BookAST -> Web / EPUB 3 / Typst PDF / one-page HTML / Markdown / TEI P5 XML / Tidy Datasets / Static Proofing UI
```

---

## Documentation Map

Read these seven canonical documents (plus auto-generated [`CATALOG_STATUS.md`](CATALOG_STATUS.md)) to understand the philosophy, architecture, operational rubric, empirical laws, live experiment log, and build topology:

1. **[`docs/MANIFESTO_AND_EVOLUTION.md`](docs/MANIFESTO_AND_EVOLUTION.md)** — Why Akshara exists ("Project Gutenberg for India"), why historical Indian books defeat off-the-shelf OCR and naive LLM pipelines, how the project evolved across six generations, and why Akshara ships transparent **Community Editions** backed by progressive distributed proofreading.
2. **[`docs/DIGITIZATION_RUBRIC.md`](docs/DIGITIZATION_RUBRIC.md)** — The 4-Gate Solo-Operator Digitization Framework: public-domain rights & scan provenance, `C1`–`C4` complexity classification, mandatory stratified canary protocol, the **100-Point Quantitative Edition Quality Rubric**, and the sustainable 5–8 books/week solo workflow.
3. **[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)** — The 5-plane storage contract (`sources/`, `books/`, `collections/`, `workspace/`, `library/`), Lean Wire Schema vs. `BlockIR` vs. `BookAST`, Gemini Batch + Explicit Context Caching + Selective 2-Page Continuation Arbiter, the **Indian Economic History** collection system, and the static proofing UI + stateless Cloudflare Worker PR relay.
4. **[`docs/HARD_WON_LESSONS.md`](docs/HARD_WON_LESSONS.md)** — Every empirical lesson paid for across 450+ runs and 43 historical volumes across `akshara_rebuild` and `akshara_new` (Archive.org JP2 blots, native-pixel adaptive DPI, Gemini thinking floors, autoregressive table-total self-reconciliation, CSX mojibake vetoes, NFD diacritic loss, split footnotes, quarto shoulder headers, and more).
5. **[`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md)** — Package map, schema contracts, 23-subcommand CLI workflows, 3-tier edition reports, verification suite, and the current status with the step-by-step routine for a new book (§4).
6. **[`docs/LAB_NOTEBOOK.md`](docs/LAB_NOTEBOOK.md)** — Anti-sprawl reverse-chronological empirical log of live model bake-offs, prompt experiments, spend telemetry, and promoted laws.
7. **[`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md)** — The canonical record of every quality experiment: the protocol, the hard-page exam and its scoring rules, and all results with costs and decisions.

---

## Five-Plane Repository Layout

```text
akshara_new/
  AGENTS.md             Non-negotiable architectural invariants & hygiene contract (`D38`/`D39`)
  DECISIONS.md          Append-only architectural decision ledger (`D1`–`D39+`)
  CATALOG_STATUS.md     Auto-generated digitized-book finder, shelf links, spend ledger & queued registry
  collections/          Declarative collection presets (e.g. indian-economic-history.toml)
  books/<book_id>/      Git-tracked canonical book state: book.toml (with active_run_id), dossier.md,
                        chapter_map.json, anchor-matched corrections/, and page-scoped proof_ledger.json
  sources/              Immutable raw PDFs & JP2-deblotted .originals.pdf (gitignored)
  workspace/
    runs/<book>/<run>/  Immutable extraction evidence, run.log, events.jsonl, run_summary.json, & BlockIR
    experiments/        Isolated canaries, probes, and model bake-offs (never mixed with canonical runs)
    builds/previews/    Isolated compiled previews for experiments/partial runs (never touches library/)
  library/              Canonical published editions: Web HTML, Hugo, EPUB 3, Typst PDF, one-page HTML, Markdown,
                        TEI P5 XML, Diplomatic + Tidy CSV/JSON datasets, EDITORIAL_NOTE.md, EDITION_REPORT.md,
                        PROOFING_BRIEFING.md, & lossless proofing shard link integration
  reviews/              Active audits & wave handovers (<= 5 files; superseded briefs archived in reviews/archive/)
  config/               Fail-closed model pricing table (with scheduled_rates)
  schemas/ prompts/     Lean VLM wire contracts & deterministic AST schemas (7 schemas, 7 prompts)
  src/akshara/          Compiler package (64 Python files across 7 subpackages, 25 CLI subcommands; `akshara size-budget`)
  benchmarks/exam/      The fixed hard-page exam (scans, answer key, stored outputs, baseline); see `akshara benchmark --exam`
  tests/                Domain-mirrored pytest suite (`core`, `source`, `extraction`, `validation`, `compiler`, `proofing`, `governance`)
```

---

## Quickstart

```bash
# 1. Run the one quality gate (format, lint, offline tests, hard-page exam guard, dependency audit,
#    size budget). CI runs the same script on every push. It makes no model calls.
./verify

# 2. Find any already-digitized book & print direct Web/EPUB/Markdown/TEI paths (zero searching)
uv run akshara books                    # list all compiled editions
uv run akshara books moreland           # filter by title, author, year, or slug

# 3. Initialize a book in a collection (with Internet Archive ID for JP2 ingest & zero-storage scan streaming)
uv run akshara init-book early-history-tea-industry \
  --title "The Early History of the Tea Industry in North-East India" \
  --author "Harold H. Mann" --year 1918 \
  --collection indian-economic-history \
  --archive-id "cu31924013772441"

# 4. One-command Archive.org JP2 + scandata download & de-blotted .originals.pdf build
uv run akshara fetch-archive early-history-tea-industry

# 4b. Keep the Internet Archive's record of the scan (holding library, date, ppi) for the source page
uv run akshara fetch-scan-record early-history-tea-industry

# 5. Triage optical DPI, MRC layers & complexity (C1-C4), then run canary or model bake-off (--model)
uv run akshara triage-pdf sources/early-history-tea-industry.originals.pdf
uv run akshara extract early-history-tea-industry \
  --kind experiment --run-id canary-g38 \
  --pages 3,5,9,17,22,31,36,38 --max-workers 8 --cost-ceiling-usd 0.15

# 6. Run full-book extraction (supports --batch for 50% Gemini Batch API discount + 24h Context Cache)
uv run akshara extract early-history-tea-industry \
  --kind canonical --run-id g38-batch-v1 --batch --cost-ceiling-usd 0.50

# 7. Compile unified BookAST (pinning active_run_id), build $0 review sheets, & stage public bundle
uv run akshara compile famines-and-land-assessments --run-id g38-batch-v1 --set-active
uv run akshara review-sheets famines-and-land-assessments
uv run akshara publish famines-and-land-assessments --staging-dir workspace/builds/public_stage

# 8. Refresh portfolio ledger (`CATALOG_STATUS.md`), run repo health checks, & reclaim transient PNG cache
uv run akshara status
uv run akshara doctor
uv run akshara gc          # dry-run preview; pass --apply to delete regenerable PNG renders

# 9. Run $0 full-corpus evidence replay & hard-page exam guard
uv run akshara benchmark --corpus
uv run akshara benchmark --exam --candidate gemini-3.8-flash --check
```

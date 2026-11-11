# Akshara (`akshara_new`)

**An archival digitization compiler and progressive proofreading platform for India's public-domain intellectual and economic heritage.**

Built for a solo operator exploiting frontier vision-language models (`gemini-3.8-flash`, `gemini-3-flash-preview`, `gemini-3.5-flash-lite`, `gemini-4-argon` / `gemini-4-carbon`, Gemini Batch API, and Explicit Context Caching) alongside deterministic validation, unified multi-format rendering, and static zero-ops community proofreading.

```text
Scans & JP2 Originals -> Lean Wire Observations -> Typed BlockIR -> Deterministic Validators
                      -> Unified BookAST -> Web / EPUB 3 / Print HTML & PDF / Markdown / Tidy Datasets / Static Proofing UI
```

---

## Documentation Map

Read these six canonical documents (plus auto-generated [`CATALOG_STATUS.md`](CATALOG_STATUS.md)) to understand the philosophy, architecture, operational rubric, empirical laws, live experiment log, and build topology:

1. **[`docs/MANIFESTO_AND_EVOLUTION.md`](docs/MANIFESTO_AND_EVOLUTION.md)** — Why Akshara exists ("Project Gutenberg for India"), why historical Indian books defeat off-the-shelf OCR and naive LLM pipelines, how the project evolved across six generations, and why Akshara ships transparent **Community Editions** backed by progressive distributed proofreading.
2. **[`docs/DIGITIZATION_RUBRIC.md`](docs/DIGITIZATION_RUBRIC.md)** — The 4-Gate Solo-Operator Digitization Framework: public-domain rights & scan provenance, `C1`–`C4` complexity classification, mandatory stratified canary protocol, the **100-Point Quantitative Edition Quality Rubric**, and the sustainable 5–8 books/week solo workflow.
3. **[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)** — The 5-plane storage contract (`sources/`, `books/`, `collections/`, `workspace/`, `library/`), Lean Wire Schema vs. `BlockIR` vs. `BookAST`, Gemini Batch + Explicit Context Caching + Selective 2-Page Continuation Arbiter, the **Indian Economic History** collection system, and the static proofing UI + stateless Cloudflare Worker PR relay.
4. **[`docs/HARD_WON_LESSONS.md`](docs/HARD_WON_LESSONS.md)** — Every empirical lesson paid for across 444 runs and 39 historical volumes in `akshara_rebuild` (Archive.org JP2 blots, Gemini thinking floors, autoregressive table-total self-reconciliation, NFD diacritic loss, split footnotes, sideways tables, tissue guards, and more).
5. **[`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md)** — Package map, schema contracts, 15-subcommand CLI workflows, 3-tier edition reports, and verification suite.
6. **[`docs/LAB_NOTEBOOK.md`](docs/LAB_NOTEBOOK.md)** — Anti-sprawl reverse-chronological empirical log of live model bake-offs, prompt experiments, spend telemetry, and promoted laws.

---

## Five-Plane Repository Layout

```text
akshara_new/
  CATALOG_STATUS.md     Auto-generated master book matrix, spend ledger & next-action dashboard
  collections/          Declarative collection presets (e.g. indian-economic-history.toml)
  books/<book_id>/      Git-tracked canonical book state: book.toml (with active_run_id), dossier.md,
                        chapter_map.json, anchor-matched corrections/, and page-scoped proof_ledger.json
  sources/              Immutable raw PDFs & JP2-deblotted .originals.pdf (gitignored)
  workspace/
    runs/<book>/<run>/  Immutable extraction evidence, run.log, events.jsonl, run_summary.json, & BlockIR
    experiments/        Isolated canaries, probes, and model bake-offs (never mixed with canonical runs)
    builds/previews/    Isolated compiled previews for experiments/partial runs (never touches library/)
  library/              Canonical published editions: Web HTML, Hugo, EPUB 3, Print HTML/PDF, Markdown,
                        Diplomatic + Tidy CSV/JSON datasets, EDITORIAL_NOTE.md, EDITION_REPORT.md,
                        PROOFING_BRIEFING.md, & zero-storage static Proofing Studio
  config/               Fail-closed model pricing table (with scheduled_rates) & hostile page matrix
  schemas/ prompts/     Lean VLM wire contracts & deterministic AST schemas (6 schemas, 7 prompts)
  src/akshara/          Clean compiler package (~30 focused modules, 1 unified CLI with 15 subcommands)
  workers/pr_relay/     Stateless ~195-line Cloudflare Worker turning browser edits into GitHub PRs
  benchmarks/ tests/    Adjudicated table/page ground truth & pytest verification suite
```

---

## Quickstart

```bash
# 1. Run the verification suite
uv run pytest -q

# 2. Initialize or inspect a book in a collection (e.g. Indian Economic History)
uv run akshara init-book poverty-and-un-british-rule \
  --title "Poverty and Un-British Rule in India" \
  --author "Dadabhai Naoroji" --year 1901 \
  --collection indian-economic-history \
  --archive-id "povertyandunbrit00naoruoft"

# 3. Rebuild an Archive.org PDF from clean JP2 page scans (eliminating compression blots)
uv run akshara prepare-source poverty-and-un-british-rule \
  --pdf ../input/naoroji.pdf --jp2-zip ../input/naoroji_jp2.zip --scandata ../input/scandata.xml

# 4. Triage complexity (C1-C4) & run an 8-12 page canary (with strict thread-safe cost ceiling)
uv run akshara triage-pdf sources/poverty-and-un-british-rule.originals.pdf
uv run akshara extract poverty-and-un-british-rule \
  --kind experiment --run-id canary-g38 \
  --pages 1,5,12,84,210,501 --max-workers 8 --cost-ceiling-usd 0.35

# 5. Run full-book extraction (supports --batch for 50% Gemini Batch API discount + Context Caching)
uv run akshara extract poverty-and-un-british-rule \
  --kind canonical --run-id full-g38-v1 --batch --cost-ceiling-usd 3.50

# 6. Or import an existing completed run from ../akshara_rebuild/workspace/runs/
uv run akshara import-legacy famines-and-land-assessments \
  --legacy-run ../akshara_rebuild/workspace/runs/famines-and-land-assessments-in-india/full-qwen37-primary-v1

# 7. Compile unified BookAST (pinning active_run_id), Proofing Studio, & stage public bundle
uv run akshara compile famines-and-land-assessments --run-id legacy-full-qwen37-primary-v1 --set-active
uv run akshara proof-site famines-and-land-assessments
uv run akshara publish famines-and-land-assessments --staging-dir workspace/builds/public_stage

# 8. Refresh portfolio ledger (`CATALOG_STATUS.md`), run repo health checks, & reclaim transient PNG cache
uv run akshara status
uv run akshara doctor
uv run akshara gc          # dry-run preview; pass --apply to delete regenerable PNG renders
```
